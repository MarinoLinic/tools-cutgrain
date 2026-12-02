#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

#[cfg(windows)]
mod desktop;

#[cfg(windows)]
fn run() -> anyhow::Result<()> {
    use anyhow::{Context, bail};
    use std::path::PathBuf;

    let mut args = std::env::args_os().skip(1);
    let mode = args.next();
    let (project, review) = match mode.as_deref().and_then(|value| value.to_str()) {
        None | Some("--full") => (None, None),
        Some("--project") => (
            Some(PathBuf::from(
                args.next()
                    .context("--project requires a project JSON path")?,
            )),
            None,
        ),
        Some(mode @ ("--review-full" | "--review-baseline")) => {
            let scratch = PathBuf::from(args.next().context("Specify a review directory")?);
            let port = desktop::review_port(&args.next().context("Specify a review port")?)?;
            let project = args.next().map(PathBuf::from);
            (project, Some((scratch, port, mode == "--review-baseline")))
        }
        Some(other) => bail!("Unknown argument: {other}"),
    };
    if args.next().is_some() {
        bail!("Too many arguments");
    }
    desktop::run(project, review)
}

#[cfg(windows)]
fn main() {
    if let Err(error) = run() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{MB_ICONERROR, MB_OK, MessageBoxW};
        let message = format!("{error:#}");
        eprintln!("{message}");
        let automated = std::env::args_os()
            .nth(1)
            .is_some_and(|arg| arg == "--review-full" || arg == "--review-baseline");
        if !automated {
            let message: Vec<u16> = message.encode_utf16().chain([0]).collect();
            let title: Vec<u16> = "Video Tools".encode_utf16().chain([0]).collect();
            unsafe {
                MessageBoxW(
                    std::ptr::null_mut(),
                    message.as_ptr(),
                    title.as_ptr(),
                    MB_OK | MB_ICONERROR,
                );
            }
        }
        std::process::exit(1);
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("The desktop app requires Windows. Use the Video Tools CLI on this platform.");
    std::process::exit(1);
}
