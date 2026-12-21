/// <reference types="vite/client" />

import * as monaco from "monaco-editor";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";
import JsonWorker from "monaco-editor/language/json/json.worker?worker";
import CssWorker from "monaco-editor/language/css/css.worker?worker";
import HtmlWorker from "monaco-editor/language/html/html.worker?worker";
import TypeScriptWorker from "monaco-editor/language/typescript/ts.worker?worker";
import { loader } from "@monaco-editor/react";

interface MonacoEnvironmentLike {
  getWorker: (_moduleId: string, label: string) => Worker;
}

declare global {
  interface Window {
    MonacoEnvironment?: MonacoEnvironmentLike;
  }
}

window.MonacoEnvironment = {
  getWorker(_moduleId, label) {
    if (label === "json") return new JsonWorker();
    if (label === "css" || label === "scss" || label === "less")
      return new CssWorker();
    if (label === "html" || label === "handlebars" || label === "razor")
      return new HtmlWorker();
    if (["typescript", "javascript"].includes(label))
      return new TypeScriptWorker();
    return new EditorWorker();
  },
};

loader.config({ monaco });
