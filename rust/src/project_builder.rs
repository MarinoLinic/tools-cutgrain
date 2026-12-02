use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

use crate::{media, project};

pub const SIZES: [(&str, u32, u32); 8] = [
    ("portrait-480", 480, 854),
    ("landscape-480", 854, 480),
    ("square-480", 480, 480),
    ("portrait-720", 720, 1280),
    ("landscape-720", 1280, 720),
    ("portrait-1080", 1080, 1920),
    ("landscape-1080", 1920, 1080),
    ("square-1080", 1080, 1080),
];

pub struct Build<'a> {
    pub paths: &'a [PathBuf],
    pub seconds: f64,
    pub transition: &'a str,
    pub overlap: Option<f64>,
    pub size: &'a str,
    pub fps: f64,
    pub text: &'a str,
    pub music: Option<&'a Path>,
}

impl Build<'_> {
    pub fn recipe(&self) -> Result<Value> {
        let (_, width, height) = SIZES
            .iter()
            .find(|(size, _, _)| *size == self.size)
            .context("Unknown canvas size")?;
        let overlap = self
            .overlap
            .unwrap_or_else(|| project::transition_default(self.transition, self.fps));
        let clips = self
            .paths
            .iter()
            .map(|file| -> Result<_> {
                Ok(
                    json!({"path":media::absolute(file)?,"duration":self.seconds,
                "transition":{"type":self.transition,"duration":overlap}}),
                )
            })
            .collect::<Result<Vec<_>>>()?;
        let texts = if self.text.is_empty() {
            vec![]
        } else {
            vec![json!({"text":self.text,"size":f64::from(*width)/14.,"y":0.5,"box":false})]
        };
        let mut recipe = json!({"version":1,"canvas":{"width":width,"height":height,"fps":self.fps,"fit":"cover"},
            "clips":clips,"texts":texts});
        if let Some(music) = self.music {
            recipe["music"] = json!({"path":media::absolute(music)?,"volume":0.65,"loop":true});
        }
        Ok(recipe)
    }
}

fn file_hash(path: &Path) -> Result<String> {
    let source = File::open(path)?;
    let mut buffer = vec![0_u8; 1024 * 1024];
    let mut hasher = Sha256::new();
    let mut source = source;
    loop {
        let read = source.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(format!("{:x}", hasher.finalize()))
}

struct BundleAssets {
    folder: PathBuf,
    copied: HashMap<PathBuf, String>,
}

impl BundleAssets {
    fn install(&mut self, source: &Path) -> Result<String> {
        if let Some(relative) = self.copied.get(source) {
            return Ok(relative.clone());
        }
        let hash = file_hash(source)?;
        let extension = media::ext(source);
        let name = if extension.is_empty() {
            hash.clone()
        } else {
            format!("{hash}.{extension}")
        };
        let path = self.folder.join(&name);
        if !path.exists() {
            let mut pending = tempfile::NamedTempFile::new_in(&self.folder)?;
            io::copy(&mut File::open(source)?, &mut pending)?;
            pending.as_file().sync_all()?;
            ensure!(
                file_hash(pending.path())? == hash,
                "Media changed while making a portable copy"
            );
            if let Err(error) = pending.persist_noclobber(&path) {
                if error.error.kind() != io::ErrorKind::AlreadyExists {
                    return Err(error.into());
                }
            }
        }
        ensure!(
            path.is_file() && file_hash(&path)? == hash,
            "Conflicting asset: {}",
            path.display()
        );
        let relative = format!("assets/{name}");
        self.copied.insert(source.to_owned(), relative.clone());
        Ok(relative)
    }

    fn set_path(&mut self, record: &mut Value, include_mask: bool) -> Result<()> {
        let source = PathBuf::from(record["path"].as_str().context("Missing media path")?);
        if record.get("name").is_none() {
            record["name"] = json!(source.file_name().unwrap_or_default().to_string_lossy());
        }
        record["path"] = json!(self.install(&source)?);
        if let Some(mask) = record["mask"]
            .as_str()
            .filter(|mask| include_mask && !mask.is_empty())
        {
            record["mask"] = json!(self.install(Path::new(mask))?);
        }
        Ok(())
    }
}

pub fn save_bundle(raw: &Value, folder: &Path, base: &Path, overwrite: bool) -> Result<Value> {
    let mut recipe = project::validate(raw, base)?;
    let folder = media::absolute(folder)?;
    let manifest = folder.join("project.json");
    ensure!(
        !manifest.exists() || overwrite,
        "Project exists: {}; use overwrite to keep a backup and replace it",
        manifest.display()
    );
    ensure!(!folder.is_file(), "Project destination must be a folder");
    let mut assets = BundleAssets {
        folder: folder.join("assets"),
        copied: HashMap::new(),
    };
    fs::create_dir_all(&assets.folder)?;
    fs::create_dir_all(folder.join("exports"))?;

    for collection in ["clips", "overlays", "audio_tracks"] {
        for record in recipe[collection]
            .as_array_mut()
            .context("Missing project collection")?
        {
            assets.set_path(record, collection == "overlays")?;
        }
    }
    if project::truthy(&recipe["music"]) {
        assets.set_path(&mut recipe["music"], false)?;
    }
    recipe["managed"] = json!(true);
    let mut result = project::plans::write_manifest(&recipe, &manifest, &folder, overwrite)?;
    match OpenOptions::new().write(true).create_new(true).open(folder.join("PROJECT.md")) {
        Ok(mut overview) => overview.write_all(
            b"# Video project\n\nEdit project.json or open it in Video Tools.\n\n- assets/: copied media; originals are preserved.\n- exports/: finished movies.\n- project.json: portable timeline.\n"
        )?,
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
        Err(error) => return Err(error.into()),
    }
    result["folder"] = json!(folder);
    Ok(result)
}
