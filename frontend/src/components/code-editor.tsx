/**
 * The workspace's code editor (Figma page 9): CodeMirror 6 with Python and Markdown highlighting, line numbers,
 * and a way to jump to a line (a Python error's). Loaded only on the workspace page (components/workspace.tsx).
 */
"use client";

import { markdown } from "@codemirror/lang-markdown";
import { python } from "@codemirror/lang-python";
import CodeMirror, { EditorView } from "@uiw/react-codemirror";
import { useEffect, useMemo, useRef } from "react";

const look = EditorView.theme({
  "&": { fontSize: "13px", backgroundColor: "var(--color-surface)" },
  ".cm-content": { fontFamily: "var(--font-mono), ui-monospace, monospace", padding: "14px 0" },
  ".cm-gutters": { backgroundColor: "var(--color-surface)", color: "var(--color-ink-3)", border: "none" },
  ".cm-activeLine, .cm-activeLineGutter": { backgroundColor: "color-mix(in srgb, var(--color-accent-soft) 55%, transparent)" },
  "&.cm-focused": { outline: "none" },
});

export default function CodeEditor({ value, language, readOnly, onChange, jump }: {
  value: string;
  language: "python" | "markdown" | "text";
  readOnly: boolean;
  onChange: (value: string) => void;
  /** A line to move to (a new object each time, so the same line can be asked twice). */
  jump: { line: number } | null;
}) {
  const view = useRef<EditorView | null>(null);
  const extensions = useMemo(() => [look, EditorView.lineWrapping,
    ...(language === "python" ? [python()] : language === "markdown" ? [markdown()] : [])], [language]);

  useEffect(() => {
    const v = view.current;
    if (!jump || !v) return;
    const line = v.state.doc.line(Math.min(Math.max(jump.line, 1), v.state.doc.lines));
    v.dispatch({ selection: { anchor: line.from, head: line.to }, scrollIntoView: true });
    v.focus();
  }, [jump]);

  return (
    <CodeMirror value={value} extensions={extensions} readOnly={readOnly} editable={!readOnly} onChange={onChange}
      onCreateEditor={(v) => { view.current = v; }} basicSetup={{ foldGutter: false, highlightActiveLine: !readOnly }}
      minHeight="420px" maxHeight="640px" aria-label="Code editor" />
  );
}
