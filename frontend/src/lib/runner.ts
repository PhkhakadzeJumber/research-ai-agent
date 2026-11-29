/**
 * The page's side of the Python runner (public/pyodide-worker.js): starts the worker, sends a run, streams what
 * comes back, and ends it on Stop or after the time limit (a new worker starts on the next run; the browser keeps
 * Pyodide's files, so that is quick).
 */

export const RUN_LIMIT_SECONDS = 60;

export type RunEvent =
  | { type: "status"; text: string }
  | { type: "stdout" | "stderr"; text: string }
  | { type: "image"; data: string }
  | { type: "error"; traceback: string }
  | { type: "done"; ok: boolean; seconds: number; stopped?: "stop" | "timeout" };

export class PythonRunner {
  private worker: Worker | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private onEvent: ((e: RunEvent) => void) | null = null;

  /** Whether a run is going. */
  busy = false;

  run(files: { path: string; content: string }[], entry: string, onEvent: (e: RunEvent) => void) {
    if (this.busy) return;
    this.busy = true;
    this.onEvent = onEvent;
    if (!this.worker) this.worker = new Worker("/pyodide-worker.js");
    this.worker.onmessage = (message: MessageEvent<RunEvent>) => {
      if (message.data.type === "done") this.finish();
      onEvent(message.data);
    };
    this.worker.onerror = () => {
      onEvent({ type: "error", traceback: "Python couldn't start in this browser (is it online?)." });
      this.stop();
    };
    this.timer = setTimeout(() => this.stop("timeout"), RUN_LIMIT_SECONDS * 1000);
    this.worker.postMessage({ type: "run", files, entry });
  }

  /** Ends the run now: the worker is closed (a running Python can't be interrupted otherwise). */
  stop(reason: "stop" | "timeout" = "stop") {
    if (!this.busy) return;
    this.worker?.terminate();
    this.worker = null;
    const onEvent = this.onEvent;
    this.finish();
    onEvent?.({ type: "done", ok: false, seconds: 0, stopped: reason });
  }

  dispose() {
    this.worker?.terminate();
    this.worker = null;
    this.finish();
  }

  private finish() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.busy = false;
  }
}
