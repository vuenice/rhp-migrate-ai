"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Play, RefreshCw, Square, Trash2 } from "lucide-react";
import { LogLine, TerminalUI } from "@/components/ui/terminal";

interface WorkspaceTerminalProps {
  workspaceId: string;
  onSelectLocation?: (file: string, line?: number, column?: number) => void;
}

type ConnectionState = "connecting" | "connected" | "disconnected" | "error";

function buildWsUrl(workspaceId: string): string {
  const encodedId = encodeURIComponent(workspaceId);
  const envBase = process.env.NEXT_PUBLIC_WS_URL?.trim();
  if (envBase) {
    return `${envBase.replace(/\/+$/, "")}/api/ws/workspace/${encodedId}/cli`;
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.hostname || "127.0.0.1";
    return `${proto}//${host}:8000/api/ws/workspace/${encodedId}/cli`;
  }
  return `ws://127.0.0.1:8000/api/ws/workspace/${encodedId}/cli`;
}

export function WorkspaceTerminal({
  workspaceId,
  onSelectLocation,
}: WorkspaceTerminalProps) {
  const [lines, setLines] = useState<LogLine[]>([
    { text: "rhp-migrate-ai live CLI console", type: "muted" },
    { text: "Type 'help' or use the action buttons above to run rhp lint / rhp migrate.", type: "muted" },
  ]);
  const [connState, setConnState] = useState<ConnectionState>("connecting");
  const [isRunning, setIsRunning] = useState(false);
  const [input, setInput] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [historyIdx, setHistoryIdx] = useState(-1);

  const wsRef = useRef<WebSocket | null>(null);

  const appendLine = useCallback((line: LogLine) => {
    setLines((prev) => [...prev.slice(-1500), line]);
  }, []);

  const connect = useCallback(() => {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }

    setConnState("connecting");
    const url = buildWsUrl(workspaceId);
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => {
      setConnState("connected");
    };

    ws.onclose = () => {
      setConnState((prev) => (prev === "error" ? "error" : "disconnected"));
      setIsRunning(false);
    };

    ws.onerror = () => {
      setConnState("error");
      setIsRunning(false);
      appendLine({
        text: "WebSocket connection error. Ensure FastAPI backend is running on port 8000.",
        type: "error",
      });
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        const type = msg.type as string;

        if (type === "ready") {
          appendLine({
            text: `Connected to workspace ${msg.workspace_id}`,
            type: "success",
          });
          return;
        }

        if (type === "pong") {
          appendLine({ text: "pong", type: "muted" });
          return;
        }

        if (type === "started") {
          setIsRunning(true);
          const flags =
            msg.action === "lint"
              ? `--format=ndjson${msg.fix ? " --fix" : ""}`
              : `--stream --php-version=${msg.php_version ?? 7}${msg.dry_run ? " --dry-run" : ""}`;
          appendLine({
            text: `rhp ${msg.action} ${msg.path || "."} ${flags}`,
            type: "command",
          });
          return;
        }

        if (type === "diagnostic") {
          const d = msg.diagnostic || {};
          const sev = String(d.severity || "warning").toLowerCase();
          const lineType: LogLine["type"] =
            sev === "error" || sev === "fatal" ? "error" : "warn";
          const loc = d.file
            ? `${d.file}:${d.line ?? 1}:${d.column ?? 1}`
            : `project:${d.line ?? 1}:${d.column ?? 1}`;
          const code = d.rule_id ? `(${d.rule_id}) ` : "";
          appendLine({
            text: `[${sev.toUpperCase()}] ${loc} ${code}${d.message || ""}`.trim(),
            type: lineType,
            file: d.file || undefined,
            line: d.line,
            column: d.column,
          });
          return;
        }

        if (type === "file") {
          const r = msg.result || {};
          const errs = Array.isArray(r.errors) ? r.errors : [];
          const warns = Array.isArray(r.warnings) ? r.warnings : [];
          if (r.modified) {
            appendLine({
              text: `[MODIFIED] ${r.file_path} (${r.ast_edits ?? 0} AST edit(s))`,
              type: "success",
              file: r.file_path,
            });
          } else {
            appendLine({
              text: `[SCANNED] ${r.file_path}`,
              type: "muted",
              file: r.file_path,
            });
          }
          for (const err of errs) {
            appendLine({
              text: `  [ERROR] ${r.file_path}: ${err}`,
              type: "error",
              file: r.file_path,
            });
          }
          for (const w of warns) {
            appendLine({
              text: `  [WARN] ${r.file_path}: ${w}`,
              type: "warn",
              file: r.file_path,
            });
          }
          return;
        }

        if (type === "progress") {
          const data = msg.data || {};
          const ev = msg.event || data.event || "progress";
          if (ev === "file_start" && data.file) {
            appendLine({
              text: `[${data.index ?? "?"}/${data.total ?? "?"}] Checking ${data.file}...`,
              type: "muted",
            });
          } else if (ev === "file_modified" && data.file) {
            appendLine({
              text: `[MODIFIED] ${data.file}`,
              type: "success",
              file: data.file,
            });
          } else if (ev === "start" && data.total_files !== undefined) {
            appendLine({
              text: `Scanning ${data.total_files} file(s)...`,
              type: "info",
            });
          }
          return;
        }

        if (type === "log") {
          appendLine({ text: String(msg.line ?? ""), type: "info" });
          return;
        }

        if (type === "done") {
          setIsRunning(false);
          const rep = msg.report || {};
          const rc = msg.returncode ?? 0;
          if (msg.action === "lint") {
            appendLine({
              text: `Done (exit ${rc}): ${rep.errors ?? 0} error(s), ${rep.warnings ?? 0} warning(s)`,
              type: rc === 0 ? "success" : (rep.errors ?? 0) > 0 ? "error" : "warn",
            });
          } else {
            appendLine({
              text: `Done (exit ${rc}): ${rep.files_scanned ?? 0} scanned, ${rep.files_modified ?? 0} modified`,
              type: rc === 0 ? "success" : "error",
            });
          }
          return;
        }

        if (type === "cancelled") {
          setIsRunning(false);
          appendLine({ text: "[CANCELLED]", type: "warn" });
          return;
        }

        if (type === "error") {
          setIsRunning(false);
          appendLine({ text: `[ERROR] ${msg.message || "Unknown error"}`, type: "error" });
        }
      } catch {
        appendLine({ text: String(event.data), type: "info" });
      }
    };
  }, [workspaceId, appendLine]);

  useEffect(() => {
    connect();
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [connect]);

  const sendPayload = (payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      appendLine({
        text: "WebSocket is not connected. Click Reconnect to connect.",
        type: "error",
      });
      return;
    }
    ws.send(JSON.stringify(payload));
  };

  const handleCommand = (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed) return;

    const parts = trimmed.split(/\s+/);
    const cmd = parts[0].toLowerCase();

    if (cmd === "clear") {
      setLines([]);
      return;
    }

    if (cmd === "help") {
      appendLine({ text: trimmed, type: "command" });
      appendLine({
        text: [
          "Available commands:",
          "  lint [--fix]              Run rhp lint --format=ndjson",
          "  migrate [--dry-run]       Run rhp migrate --stream",
          "  cancel | stop             Cancel active command",
          "  ping                      Check WebSocket connection",
          "  clear                     Clear terminal output (Ctrl+L)",
        ].join("\n"),
        type: "info",
      });
      return;
    }

    if (cmd === "lint") {
      const fix = parts.includes("--fix");
      sendPayload({ action: "lint", fix });
      return;
    }

    if (cmd === "migrate") {
      const dryRun = parts.includes("--dry-run");
      const php8 = parts.includes("--php8") || parts.includes("--php-version=8");
      sendPayload({ action: "migrate", dry_run: dryRun, php_version: php8 ? 8 : 7 });
      return;
    }

    if (cmd === "cancel" || cmd === "stop") {
      sendPayload({ action: "cancel" });
      return;
    }

    if (cmd === "ping") {
      appendLine({ text: "ping", type: "command" });
      sendPayload({ action: "ping" });
      return;
    }

    appendLine({ text: trimmed, type: "command" });
    appendLine({
      text: `Unknown command '${cmd}'. Type 'help' for available commands.`,
      type: "warn",
    });
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed) return;
    setHistory((prev) => [trimmed, ...prev.slice(0, 49)]);
    setHistoryIdx(-1);
    setInput("");
    handleCommand(trimmed);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.ctrlKey && e.key.toLowerCase() === "l") {
      e.preventDefault();
      setLines([]);
      return;
    }
    if (e.key === "ArrowUp" && history.length > 0) {
      e.preventDefault();
      const next = Math.min(historyIdx + 1, history.length - 1);
      setHistoryIdx(next);
      setInput(history[next]);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      if (historyIdx <= 0) {
        setHistoryIdx(-1);
        setInput("");
      } else {
        const next = historyIdx - 1;
        setHistoryIdx(next);
        setInput(history[next]);
      }
    }
  };

  const statusPill = (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium border ${
        connState === "connected"
          ? "bg-emerald-500/10 text-emerald-400 border-emerald-500/30"
          : connState === "connecting"
          ? "bg-sky-500/10 text-sky-400 border-sky-500/30"
          : "bg-rose-500/10 text-rose-400 border-rose-500/30"
      }`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          connState === "connected"
            ? "bg-emerald-400"
            : connState === "connecting"
            ? "bg-sky-400 animate-pulse"
            : "bg-rose-400"
        }`}
      />
      <span>{connState}</span>
    </span>
  );

  const headerActions = (
    <div className="flex flex-wrap items-center gap-1.5">
      {statusPill}
      <button
        type="button"
        disabled={isRunning || connState !== "connected"}
        onClick={() => sendPayload({ action: "lint", fix: true })}
        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/25 disabled:opacity-40 cursor-pointer"
      >
        <Play className="h-3 w-3" />
        <span>Lint --fix</span>
      </button>
      <button
        type="button"
        disabled={isRunning || connState !== "connected"}
        onClick={() => sendPayload({ action: "migrate", dry_run: false })}
        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs bg-sky-500/15 text-sky-300 border border-sky-500/30 hover:bg-sky-500/25 disabled:opacity-40 cursor-pointer"
      >
        <Play className="h-3 w-3" />
        <span>Migrate</span>
      </button>
      {isRunning && (
        <button
          type="button"
          onClick={() => sendPayload({ action: "cancel" })}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs bg-rose-500/15 text-rose-300 border border-rose-500/30 hover:bg-rose-500/25 cursor-pointer"
        >
          <Square className="h-3 w-3" />
          <span>Stop</span>
        </button>
      )}
      {connState !== "connected" && (
        <button
          type="button"
          onClick={connect}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-zinc-300 border border-white/10 hover:bg-white/10 cursor-pointer"
        >
          <RefreshCw className="h-3 w-3" />
          <span>Reconnect</span>
        </button>
      )}
      <button
        type="button"
        onClick={() => setLines([])}
        title="Clear terminal (Ctrl+L)"
        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-zinc-400 hover:bg-white/10 hover:text-zinc-200 cursor-pointer"
      >
        <Trash2 className="h-3 w-3" />
        <span>Clear</span>
      </button>
    </div>
  );

  const footer = (
    <form
      onSubmit={handleSubmit}
      className="flex items-center gap-2 border-t border-white/[0.06] bg-white/[0.02] px-4 py-2.5 font-mono text-[13px]"
    >
      <span className="select-none text-emerald-400 font-semibold">$</span>
      <input
        type="text"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Type 'lint --fix', 'migrate', 'cancel', 'help'..."
        autoComplete="off"
        autoCapitalize="off"
        autoCorrect="off"
        spellCheck={false}
        className="w-full bg-transparent border-none outline-none text-zinc-100 placeholder:text-zinc-500"
      />
    </form>
  );

  return (
    <TerminalUI
      title={`rhp cli — ${workspaceId}`}
      lines={lines}
      showLineNumbers
      isRunning={isRunning}
      headerActions={headerActions}
      footer={footer}
      onSelectLocation={onSelectLocation}
    />
  );
}
