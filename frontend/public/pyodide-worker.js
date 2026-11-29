/*
 * Runs the workspace's Python in the browser (Figma page 9): Pyodide (CPython compiled to WebAssembly) in a Web
 * Worker, so the page never freezes. The code never reaches Eureka's server.
 *
 * Messages in:  {type: "run", files: [{path, content}], entry: "experiment.py"}
 * Messages out: {type: "status", text} · {type: "stdout"|"stderr", text} · {type: "image", data: <base64 png>}
 *               {type: "error", traceback} · {type: "done", seconds, ok}
 * Stop and the time limit end the worker from the page (worker.terminate()); the next run starts a new one.
 */
const PYODIDE_VERSION = "0.29.5"; // pinned; the CDN serves Pyodide's own builds (numpy, pandas, matplotlib, …)
const INDEX_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
const ROOT = "/home/pyodide/ws";

let pyodidePromise = null;
let runFailed = false;

function post(message) {
  self.postMessage(message);
}

async function getPyodide() {
  if (!pyodidePromise) {
    pyodidePromise = (async () => {
      post({ type: "status", text: "Preparing Python in your browser… about 15 MB, downloaded once and then kept by your browser." });
      importScripts(`${INDEX_URL}pyodide.js`);
      // eslint-disable-next-line no-undef
      const pyodide = await loadPyodide({ indexURL: INDEX_URL });
      pyodide.registerJsModule("eureka_ui", {
        image: (data) => post({ type: "image", data }),
        error: (traceback) => { runFailed = true; post({ type: "error", traceback }); },
      });
      return pyodide;
    })();
  }
  return pyodidePromise;
}

const SETUP = `
import os, sys
def _eureka_show(*args, **kwargs):
    import io, base64
    import matplotlib.pyplot as plt
    import eureka_ui
    for number in plt.get_fignums():
        buffer = io.BytesIO()
        plt.figure(number).savefig(buffer, format="png", dpi=110, bbox_inches="tight")
        eureka_ui.image(base64.b64encode(buffer.getvalue()).decode())
    plt.close("all")
try:
    import matplotlib
    matplotlib.use("agg")
    import matplotlib.pyplot as _plt
    _plt.show = _eureka_show
except ImportError:
    pass
`;

async function run({ files, entry }) {
  const started = performance.now();
  const pyodide = await getPyodide();
  const { FS } = pyodide;
  // a fresh copy of the files for every run (edits since the last run included)
  try { FS.lookupPath(ROOT); pyodide.runPython(`import shutil; shutil.rmtree(${JSON.stringify(ROOT)})`); } catch { /* first run */ }
  FS.mkdirTree(ROOT);
  for (const f of files) {
    const cut = f.path.lastIndexOf("/");
    if (cut > 0) FS.mkdirTree(`${ROOT}/${f.path.slice(0, cut)}`);
    FS.writeFile(`${ROOT}/${f.path}`, f.content);
  }
  pyodide.setStdout({ batched: (text) => post({ type: "stdout", text }) });
  pyodide.setStderr({ batched: (text) => post({ type: "stderr", text }) });
  const code = files.filter((f) => f.path.endsWith(".py")).map((f) => f.content).join("\n");
  post({ type: "status", text: "Loading the libraries the code imports…" });
  await pyodide.loadPackagesFromImports(code, { messageCallback: () => {}, errorCallback: () => {} });
  post({ type: "status", text: "" });
  pyodide.runPython(SETUP);
  const entryPath = `${ROOT}/${entry}`;
  const folder = entryPath.slice(0, entryPath.lastIndexOf("/"));
  runFailed = false;
  let ok = true;
  try {
    await pyodide.runPythonAsync(`
import os, sys, runpy
root, folder, entry = ${JSON.stringify(ROOT)}, ${JSON.stringify(folder)}, ${JSON.stringify(entryPath)}
# the workspace's own modules are read again on every run, so edits count
for name, module in list(sys.modules.items()):
    if getattr(module, "__file__", "") and str(module.__file__).startswith(root):
        del sys.modules[name]
sys.path[:] = [p for p in sys.path if not str(p).startswith(root)]
sys.path.insert(0, root)
if folder != root:
    sys.path.insert(0, folder)
os.chdir(folder)
sys.argv = [entry]
try:
    runpy.run_path(entry, run_name="__main__")
except SystemExit as stop:
    if stop.code not in (None, 0):
        import eureka_ui
        eureka_ui.error(f"SystemExit: {stop.code}")
except BaseException as error:
    # the traceback as Python shows it for a script: only the user's own files, with short paths
    import traceback, eureka_ui
    frames = [f for f in traceback.extract_tb(error.__traceback__) if f.filename.startswith(root + "/")]
    for f in frames:
        f.filename = f.filename[len(root) + 1:]
    text = "Traceback (most recent call last):\\n" if frames else ""
    text += "".join(traceback.format_list(frames)) + "".join(traceback.format_exception_only(type(error), error))
    eureka_ui.error(text.rstrip())
finally:
    try:
        _eureka_show()
    except Exception:
        pass
`);
  } catch (error) {
    ok = false;
    post({ type: "error", traceback: String(error && error.message ? error.message : error) });
  }
  post({ type: "done", ok: ok && !runFailed, seconds: (performance.now() - started) / 1000 });
}

self.onmessage = (event) => {
  if (event.data && event.data.type === "run") {
    run(event.data).catch((error) => {
      post({ type: "error", traceback: `Python couldn't start: ${error && error.message ? error.message : error}` });
      post({ type: "done", ok: false, seconds: 0 });
    });
  }
};
