import sys, requests, json, os, re, shutil, subprocess, tempfile

if len(sys.argv) < 2:
    print("Error: No Gist ID provided.")
    sys.exit(1)

GIST_ID = sys.argv[1].strip()
print(f"Fetching Gist: {GIST_ID}")

def fetch_via_git(gist_id):
    tmp_dir = tempfile.mkdtemp(prefix="gist_")
    try:
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        url = f"https://gist.github.com/{gist_id}.git"
        res = subprocess.run(
            ["git", "clone", "--depth", "1", url, tmp_dir],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0:
            print(f"git clone failed (rc={res.returncode}): {res.stderr.strip()}")
            return None
        files = {}
        for name in os.listdir(tmp_dir):
            if name == ".git":
                continue
            path = os.path.join(tmp_dir, name)
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as f:
                    files[name] = {"content": f.read()}
        print(f"Fetched {len(files)} file(s) via git clone.")
        return files
    except Exception as e:
        print(f"git clone exception: {e}")
        return None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

def fetch_via_api(gist_id):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "android-nano-factory-injector",
    }
    tok = os.getenv("GIST_TOKEN", "").strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    url = f"https://api.github.com/gists/{gist_id}"
    resp = requests.get(url, headers=headers, timeout=30)
    print(f"Gist API status: {resp.status_code}")
    if resp.status_code != 200:
        print(f"Gist API error body: {resp.text[:500]}")
        return None
    data = resp.json()
    raw_files = data.get("files") or {}
    files = {}
    for fname, fobj in raw_files.items():
        if fobj.get("truncated") and fobj.get("raw_url"):
            r2 = requests.get(fobj["raw_url"], timeout=30)
            r2.raise_for_status()
            files[fname] = {"content": r2.text}
        else:
            files[fname] = {"content": fobj.get("content", "")}
    print(f"Fetched {len(files)} file(s) via GitHub API.")
    return files

files = fetch_via_git(GIST_ID)
if not files:
    print("Falling back to GitHub Gist REST API...")
    files = fetch_via_api(GIST_ID)

if not files:
    print("FATAL: Failed to download any files from Gist. Aborting instead of building empty template.")
    sys.exit(1)

print("Gist files:", ", ".join(sorted(files.keys())))

config = {"appName": "App", "packageId": "com.factory.app", "versionCode": 1}
if "config.json" in files:
    config.update(json.loads(files["config.json"]["content"]))
else:
    print("FATAL: config.json missing from Gist payload.")
    sys.exit(1)

pkg_id = config["packageId"]
app_name = config["appName"]
v_code = str(config.get("versionCode", 1))

env_file = os.getenv('GITHUB_ENV')
if env_file:
    with open(env_file, 'a') as f:
        safe_name = app_name.replace(' ', '')
        f.write(f"APP_NAME={safe_name}\n")

print(f"Injecting App: {app_name} ({pkg_id}) v{v_code}")

# 1. Update Gradle config
app_gradle_path = "app/build.gradle.kts"
with open(app_gradle_path, "r", encoding="utf-8") as f:
    gradle = f.read()
gradle = re.sub(r'applicationId\s*=\s*".*"', f'applicationId = "{pkg_id}"', gradle)
gradle = re.sub(r'namespace\s*=\s*".*"', f'namespace = "{pkg_id}"', gradle)
gradle = re.sub(r'versionCode\s*=\s*\d+', f'versionCode = {v_code}', gradle)
gradle = re.sub(r'versionName\s*=\s*".*"', f'versionName = "1.0.{v_code}"', gradle)
with open(app_gradle_path, "w", encoding="utf-8") as f:
    f.write(gradle)

# 2. Update Strings XML
strings_path = "app/src/main/res/values/strings.xml"
os.makedirs(os.path.dirname(strings_path), exist_ok=True)
with open(strings_path, "w", encoding="utf-8") as f:
    f.write(f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <string name="app_name">{app_name}</string>\n</resources>')

# 3. Clean stale Java/Kotlin files
java_root = "app/src/main/java"
if os.path.exists(java_root):
    shutil.rmtree(java_root)

pkg_path = os.path.join(java_root, pkg_id.replace('.', '/'))
os.makedirs(pkg_path, exist_ok=True)

# 4. Inject Source Files & Icons
for filename, file_data in files.items():
    content = file_data["content"]

    if filename.endswith(".kt") or filename.endswith(".java"):
        out_path = os.path.join(pkg_path, filename)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"  -> Wrote {out_path}")

    elif filename == "app_icon.xml":
        drawable_dir = "app/src/main/res/drawable"
        os.makedirs(drawable_dir, exist_ok=True)
        with open(os.path.join(drawable_dir, "ic_launcher_foreground.xml"), "w", encoding="utf-8") as f:
            f.write(content)
        with open(os.path.join(drawable_dir, "ic_launcher.xml"), "w", encoding="utf-8") as f:
            f.write(content)

        mipmap_dir = "app/src/main/res/mipmap-anydpi-v26"
        os.makedirs(mipmap_dir, exist_ok=True)
        adaptive_xml = '<?xml version="1.0" encoding="utf-8"?>\n<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n    <background android:drawable="@color/ic_launcher_background"/>\n    <foreground android:drawable="@drawable/ic_launcher_foreground"/>\n</adaptive-icon>'
        with open(os.path.join(mipmap_dir, "ic_launcher.xml"), "w", encoding="utf-8") as f:
            f.write(adaptive_xml)
        with open(os.path.join(mipmap_dir, "ic_launcher_round.xml"), "w", encoding="utf-8") as f:
            f.write(adaptive_xml)

        values_dir = "app/src/main/res/values"
        os.makedirs(values_dir, exist_ok=True)
        with open(os.path.join(values_dir, "colors.xml"), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">#070709</color>\n</resources>')
        print("  -> Wrote launcher icon drawables & mipmap-anydpi-v26 XMLs")

# 5. Execute optional factory_hook.py for native JNI / Gradle / Manifest upgrades
if "factory_hook.py" in files:
    print("Executing factory_hook.py...")
    exec(files["factory_hook.py"]["content"], {"__name__": "__main__"})

print("Injection Complete!")
