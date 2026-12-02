use anyhow::{Context, Result, bail, ensure};
use serde::Deserialize;
use std::{
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, Read, Write},
    os::windows::{
        io::{AsHandle, AsRawHandle},
        process::CommandExt,
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use windows_sys::Win32::{
    Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE, WAIT_OBJECT_0},
    System::{
        Diagnostics::ToolHelp::{
            CreateToolhelp32Snapshot, TH32CS_SNAPTHREAD, THREADENTRY32, Thread32First, Thread32Next,
        },
        JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, IsProcessInJob,
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
            JobObjectExtendedLimitInformation, SetInformationJobObject,
        },
        Threading::{
            CREATE_NO_WINDOW, CREATE_SUSPENDED, INFINITE, OpenProcess, OpenThread,
            PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SET_QUOTA, PROCESS_TERMINATE, ResumeThread,
            THREAD_SUSPEND_RESUME, WaitForSingleObject,
        },
    },
};
use winit::{
    application::ApplicationHandler,
    dpi::LogicalSize,
    event::WindowEvent,
    event_loop::{ActiveEventLoop, ControlFlow, EventLoop, EventLoopProxy},
    window::{Icon, Window, WindowId},
};
use wry::{WebContext, WebView, WebViewBuilder, WebViewBuilderExtWindows};

/// All subprocesses owned by this desktop session stop when the last job handle closes,
/// including a renderer that is still starting or waiting on a pipe.
struct ProcessJob(HANDLE);

impl ProcessJob {
    fn new() -> Result<Self> {
        let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
        ensure!(
            !handle.is_null(),
            "Create process job: {}",
            std::io::Error::last_os_error()
        );
        let job = Self(handle);
        let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let result = unsafe {
            SetInformationJobObject(
                job.0,
                JobObjectExtendedLimitInformation,
                (&raw const info).cast(),
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            )
        };
        ensure!(
            result != 0,
            "Configure process job: {}",
            std::io::Error::last_os_error()
        );
        Ok(job)
    }

    fn attach_handle(&self, handle: HANDLE) -> Result<()> {
        let mut attached = 0;
        ensure!(
            unsafe { IsProcessInJob(handle, self.0, &mut attached) } != 0,
            "Query local renderer job: {}",
            std::io::Error::last_os_error()
        );
        if attached != 0 {
            return Ok(());
        }
        let result = unsafe { AssignProcessToJobObject(self.0, handle) };
        ensure!(
            result != 0,
            "Attach local renderer process: {}",
            std::io::Error::last_os_error()
        );
        Ok(())
    }

    fn attach(&self, child: &Child) -> Result<()> {
        self.attach_handle(child.as_raw_handle())
    }

    fn attach_interpreter(&self, pid: u32) -> Result<()> {
        ensure!(
            pid != 0 && pid != std::process::id(),
            "Invalid renderer process receipt"
        );
        let handle = unsafe {
            OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA | PROCESS_TERMINATE,
                0,
                pid,
            )
        };
        ensure!(
            !handle.is_null(),
            "Open the initialized renderer: {}",
            std::io::Error::last_os_error()
        );
        let result = self.attach_handle(handle);
        unsafe {
            CloseHandle(handle);
        }
        result
    }
}

fn resume_owned_child(child: &Child) -> Result<()> {
    // Command returns the process handle, so locate the single initial thread
    // while CREATE_SUSPENDED still prevents the Python redirector from running.
    let snapshot = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0) };
    ensure!(
        snapshot != INVALID_HANDLE_VALUE,
        "Inspect suspended renderer: {}",
        std::io::Error::last_os_error()
    );
    let mut entry = THREADENTRY32 {
        dwSize: size_of::<THREADENTRY32>() as u32,
        ..Default::default()
    };
    let mut found = unsafe { Thread32First(snapshot, &mut entry) };
    let mut thread_id = None;
    while found != 0 {
        if entry.th32OwnerProcessID == child.id() {
            thread_id = Some(entry.th32ThreadID);
            break;
        }
        found = unsafe { Thread32Next(snapshot, &mut entry) };
    }
    unsafe {
        CloseHandle(snapshot);
    }
    let thread_id = thread_id.context("The suspended renderer has no initial thread")?;
    let handle = unsafe { OpenThread(THREAD_SUSPEND_RESUME, 0, thread_id) };
    ensure!(
        !handle.is_null(),
        "Open renderer initial thread: {}",
        std::io::Error::last_os_error()
    );
    let result = unsafe { ResumeThread(handle) };
    unsafe {
        CloseHandle(handle);
    }
    ensure!(result == 1, "Resume renderer initial thread failed");
    Ok(())
}

impl Drop for ProcessJob {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.0);
        }
    }
}

#[derive(Deserialize)]
struct Ready {
    pid: u32,
    port: u16,
    token: String,
}

struct Backend {
    child: Child,
    job: Option<ProcessJob>,
    origin: String,
    url: String,
}

impl Backend {
    fn start(
        local: &Path,
        project: Option<&Path>,
        work: &Path,
        data: &Path,
        log_path: &Path,
        baseline_ui: bool,
        isolated: bool,
    ) -> Result<Self> {
        let engine = local
            .parent()
            .and_then(Path::parent)
            .context("Video Tools project folder is missing")?;
        let root = engine.join("desktop");
        let bootstrap = root.join("desktop_runtime/bootstrap.py");
        ensure!(
            bootstrap.is_file() && engine.join("vt.py").is_file(),
            "Use the Video Tools executable installed by Setup Desktop.cmd."
        );
        let python = if let Some(value) = std::env::var_os("VT_DESKTOP_PYTHON") {
            PathBuf::from(value)
        } else {
            let config = local.join("python-path.txt");
            if config.is_file() {
                PathBuf::from(fs::read_to_string(config)?.trim())
            } else {
                engine.join(".venv/Scripts/python.exe")
            }
        };
        ensure!(
            python.is_file(),
            "Configured Python executable is missing: {}",
            python.display()
        );
        fs::create_dir_all(work)?;
        let log = File::create(log_path)?;
        let mut command = Command::new(python);
        command
            .args(["-B", "-X", "utf8"])
            .arg(bootstrap)
            .arg("--desktop-handshake")
            .arg("--engine")
            .arg(engine)
            .arg("--web")
            .arg(root.join("desktop_web"))
            .arg("--work")
            .arg(work)
            .arg("--data")
            .arg(data)
            .current_dir(engine)
            .env("PYTHONNOUSERSITE", "1")
            .env_remove("PYTHONPATH")
            .creation_flags(CREATE_NO_WINDOW | CREATE_SUSPENDED)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log));
        if baseline_ui {
            command.arg("--baseline-ui");
        }
        if isolated {
            command.arg("--isolated");
        }
        if let Some(path) = project {
            command.arg("--project").arg(std::path::absolute(path)?);
        }
        let job = ProcessJob::new()?;
        let mut child = command
            .spawn()
            .context("Start the local Video Tools engine")?;
        if let Err(error) = job.attach(&child).and_then(|_| resume_owned_child(&child)) {
            let _ = child.kill();
            let _ = child.wait();
            return Err(error);
        }
        let mut backend = Self {
            child,
            job: Some(job),
            origin: String::new(),
            url: String::new(),
        };
        let output = backend
            .child
            .stdout
            .take()
            .context("Get engine startup receipt")?;
        let (ready, receive) = mpsc::sync_channel(1);
        thread::spawn(move || {
            let mut reader = BufReader::new(output);
            let mut line = Vec::new();
            let receipt = (&mut reader)
                .take(4097)
                .read_until(b'\n', &mut line)
                .ok()
                .filter(|&size| (1..=4096).contains(&size))
                .and_then(|_| serde_json::from_slice::<Ready>(&line).ok());
            let _ = ready.send(receipt);
            let _ = std::io::copy(&mut reader, &mut std::io::sink());
        });
        let result = receive.recv_timeout(Duration::from_secs(20)).ok().flatten();
        let startup = result.with_context(|| {
            format!(
                "The local engine could not start. See {}.",
                log_path.display()
            )
        })?;
        ensure!(
            startup.port > 0
                && startup.token.len() == 43
                && startup
                    .token
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-'),
            "The local engine returned an invalid startup receipt"
        );
        backend
            .job
            .as_ref()
            .context("Renderer process job is missing")?
            .attach_interpreter(startup.pid)?;
        let mut input = backend
            .child
            .stdin
            .take()
            .context("Get the renderer startup handshake")?;
        input
            .write_all(b"attached\n")
            .context("Acknowledge the renderer process job")?;
        drop(input);
        backend.origin = format!("http://127.0.0.1:{}/", startup.port);
        backend.url = format!("{}#{}", backend.origin, startup.token);
        Ok(backend)
    }
}

impl Drop for Backend {
    fn drop(&mut self) {
        self.job.take();
        let _ = self.child.wait();
    }
}

enum DesktopEvent {
    BackendFinished(u32),
    CloseHandlerReady(bool),
}

struct Desktop {
    backend: Backend,
    profile: PathBuf,
    review_port: Option<u16>,
    window: Option<Window>,
    webview: Option<WebView>,
    error: Option<anyhow::Error>,
    engine_log: PathBuf,
    review_trace: Option<PathBuf>,
    events: EventLoopProxy<DesktopEvent>,
}

impl Desktop {
    fn trace(&self, message: &str) {
        let Some(path) = self.review_trace.as_ref() else {
            return;
        };
        let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) else {
            return;
        };
        let time = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default();
        let _ = writeln!(file, "{} {message}", time.as_millis());
    }

    fn open_window(&mut self, event_loop: &ActiveEventLoop) -> Result<()> {
        let icon = image::load_from_memory(include_bytes!("../assets/mark.png"))?.into_rgba8();
        let (width, height) = icon.dimensions();
        let icon = Icon::from_rgba(icon.into_raw(), width, height)?;
        let window = event_loop.create_window(
            Window::default_attributes()
                .with_title("Video Tools")
                .with_active(self.review_port.is_none())
                .with_inner_size(LogicalSize::new(1360., 820.))
                .with_min_inner_size(LogicalSize::new(784., 560.))
                .with_window_icon(Some(icon)),
        )?;
        let mut context = WebContext::new(Some(self.profile.clone()));
        let origin = self.backend.origin.clone();
        let mut builder = WebViewBuilder::new_with_web_context(&mut context)
            .with_url(&self.backend.url)
            .with_background_color((24, 27, 30, 255))
            .with_autoplay(true)
            .with_navigation_handler(move |uri| uri.starts_with(&origin))
            .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny);
        if let Some(port) = self.review_port {
            builder = builder.with_additional_browser_args(format!(
                "--remote-debugging-address=127.0.0.1 --remote-debugging-port={port}"
            ));
        }
        let webview = builder.build(&window)?;
        self.webview = Some(webview);
        self.window = Some(window);
        self.trace("native window ready");
        Ok(())
    }
}

impl ApplicationHandler<DesktopEvent> for Desktop {
    fn resumed(&mut self, event_loop: &ActiveEventLoop) {
        if self.window.is_none()
            && let Err(error) = self.open_window(event_loop)
        {
            self.error = Some(error.context("Open Windows WebView2"));
            event_loop.exit();
        }
    }

    fn window_event(&mut self, event_loop: &ActiveEventLoop, _id: WindowId, event: WindowEvent) {
        if matches!(event, WindowEvent::CloseRequested) {
            self.trace("window close requested");
            let events = self.events.clone();
            let attempted = self.webview.as_ref().is_some_and(|view| {
                view.evaluate_script_with_callback(
                    "(() => { if (!window.VideoToolsDesktop) return false; \
                     return window.VideoToolsDesktop.close(); })()",
                    move |result| {
                        let _ =
                            events.send_event(DesktopEvent::CloseHandlerReady(result == "true"));
                    },
                )
                .is_ok()
            });
            if !attempted {
                event_loop.exit();
            }
        }
        if matches!(event, WindowEvent::Destroyed) {
            self.trace("window destroyed");
            event_loop.exit();
        }
    }

    fn user_event(&mut self, event_loop: &ActiveEventLoop, event: DesktopEvent) {
        let wait = match event {
            DesktopEvent::BackendFinished(wait) => wait,
            DesktopEvent::CloseHandlerReady(handled) => {
                self.trace(&format!("page close handler available: {handled}"));
                if !handled {
                    event_loop.exit();
                }
                return;
            }
        };
        self.trace(&format!("backend wait completed: {wait}"));
        let result = if wait == WAIT_OBJECT_0 {
            self.backend.child.wait().map_err(anyhow::Error::from)
        } else {
            Err(anyhow::anyhow!(
                "Could not watch the local renderer process"
            ))
        };
        match result {
            Ok(status) => {
                self.trace(&format!("backend exit code {:?}", status.code()));
                if !status.success() {
                    self.error = Some(anyhow::anyhow!(
                        "The local engine exited. See {}.",
                        self.engine_log.display()
                    ));
                }
            }
            Err(error) => self.error = Some(error),
        }
        event_loop.exit();
    }
}

pub fn run(project: Option<PathBuf>, review: Option<(PathBuf, u16, bool)>) -> Result<()> {
    let binary = std::env::current_exe()?;
    let local = binary.parent().context("Application folder")?;
    let (profile, work, data, log_path, review_port, baseline_ui) = match review {
        Some((scratch, port, baseline_ui)) => {
            ensure!(port >= 1024, "Choose an unprivileged WebView review port");
            let scratch = std::path::absolute(scratch)?;
            fs::create_dir_all(&scratch)?;
            (
                scratch.join("profile"),
                scratch.join("work"),
                scratch.join("data"),
                scratch.join("engine-error.log"),
                Some(port),
                baseline_ui,
            )
        }
        None => {
            let work = std::env::var_os("VT_DESKTOP_WORK_DIR")
                .map_or_else(|| local.join("work"), PathBuf::from);
            (
                local.join("webview2"),
                work,
                local.join("data"),
                local.join("desktop-last-error.log"),
                None,
                false,
            )
        }
    };
    let work = std::path::absolute(work)?;
    let backend = Backend::start(
        local,
        project.as_deref(),
        &work,
        &data,
        &log_path,
        baseline_ui,
        review_port.is_some(),
    )?;
    let process = backend.child.as_handle().try_clone_to_owned()?;
    let event_loop = EventLoop::<DesktopEvent>::with_user_event().build()?;
    event_loop.set_control_flow(ControlFlow::Wait);
    let proxy = event_loop.create_proxy();
    let events = proxy.clone();
    thread::spawn(move || {
        // A Windows process handle becomes signaled exactly once, on exit.
        let result = unsafe { WaitForSingleObject(process.as_raw_handle(), INFINITE) };
        let _ = proxy.send_event(DesktopEvent::BackendFinished(result));
    });
    let review_trace = review_port.map(|_| log_path.with_file_name("window-lifecycle.log"));
    let mut desktop = Desktop {
        backend,
        profile,
        review_port,
        window: None,
        webview: None,
        error: None,
        engine_log: log_path,
        review_trace,
        events,
    };
    desktop.trace(&format!(
        "desktop PID {}, backend PID {}",
        std::process::id(),
        desktop.backend.child.id()
    ));
    event_loop.run_app(&mut desktop)?;
    desktop.webview.take();
    if let Some(error) = desktop.error.take() {
        return Err(error);
    }
    Ok(())
}

pub fn review_port(value: &std::ffi::OsStr) -> Result<u16> {
    let Some(value) = value.to_str() else {
        bail!("The review port must be numeric");
    };
    value.parse().context("The review port must be numeric")
}
