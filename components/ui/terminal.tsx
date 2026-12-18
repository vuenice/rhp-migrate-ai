"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Copy, Terminal as TerminalIcon } from "lucide-react";

export type LogLine = {
  text: string;
  type?: "command" | "info" | "success" | "warn" | "error" | "muted";
  file?: string;
  line?: number;
  column?: number;
};

interface TerminalUIProps {
  title?: string;
  lines: LogLine[];
  showLineNumbers?: boolean;
  isRunning?: boolean;
  headerActions?: React.ReactNode;
  footer?: React.ReactNode;
  onSelectLocation?: (file: string, line?: number, column?: number) => void;
}

export function TerminalUI({
  title = "deploy — zsh",
  lines,
  showLineNumbers = false,
  isRunning = false,
  headerActions,
  footer,
  onSelectLocation,
}: TerminalUIProps) {
  const [copied, setCopied] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = bodyRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [lines]);

  const handleCopy = () => {
    const rawText = lines.map((l) => l.text).join("\n");
    navigator.clipboard.writeText(rawText);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const getLineColor = (type?: LogLine["type"]) => {
    switch (type) {
      case "command":
        return "text-zinc-100 font-medium";
      case "success":
        return "text-emerald-400";
      case "warn":
        return "text-amber-400";
      case "error":
        return "text-rose-400";
      case "muted":
        return "text-zinc-500";
      default:
        return "text-zinc-300";
    }
  };

  return (
    <div className="group relative w-full overflow-hidden rounded-xl border border-white/10 bg-[#0d1117] shadow-2xl shadow-black/50">
      {/* Subtle top highlight line */}
      <div className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-white/20 to-transparent" />

      {/* Window Title Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.06] bg-white/[0.02] px-4 py-3 backdrop-blur-md">
        <div className="flex items-center gap-2">
          <span className="h-3 w-3 rounded-full bg-[#ff5f56] ring-1 ring-inset ring-black/20" />
          <span className="h-3 w-3 rounded-full bg-[#ffbd2e] ring-1 ring-inset ring-black/20" />
          <span className="h-3 w-3 rounded-full bg-[#27c93f] ring-1 ring-inset ring-black/20" />
        </div>

        <div className="flex items-center gap-1.5 text-xs font-medium text-zinc-400">
          <TerminalIcon className="h-3.5 w-3.5 text-zinc-500" />
          <span>{title}</span>
        </div>

        <div className="flex items-center gap-2">
          {headerActions}
          <button
            type="button"
            onClick={handleCopy}
            aria-label="Copy terminal output"
            className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-zinc-400 transition hover:bg-white/10 hover:text-zinc-200 cursor-pointer"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span className="text-emerald-400">Copied</span>
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                <span>Copy</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Terminal Body */}
      <div
        ref={bodyRef}
        className="max-h-[420px] min-h-[260px] overflow-y-auto p-5 font-mono text-[13px] leading-6 select-text scrollbar-thin scrollbar-track-transparent scrollbar-thumb-zinc-800"
      >
        {lines.map((line, idx) => {
          const clickable = Boolean(line.file && onSelectLocation);
          return (
            <div
              key={idx}
              className="flex items-start rounded px-1.5 transition-colors hover:bg-white/[0.03]"
            >
              {showLineNumbers && (
                <span className="mr-4 w-6 shrink-0 select-none text-right text-zinc-600">
                  {idx + 1}
                </span>
              )}

              {line.type === "command" && (
                <span className="mr-2.5 select-none text-emerald-400">$</span>
              )}

              {clickable ? (
                <button
                  type="button"
                  onClick={() => onSelectLocation?.(line.file!, line.line, line.column)}
                  className={`whitespace-pre-wrap break-all font-mono text-left hover:underline cursor-pointer ${getLineColor(line.type)}`}
                >
                  {line.text}
                </button>
              ) : (
                <pre className={`whitespace-pre-wrap break-all font-mono ${getLineColor(line.type)}`}>
                  {line.text}
                </pre>
              )}
            </div>
          );
        })}

        {isRunning && (
          <div className="px-1.5 pt-1 font-mono text-xs text-sky-400/80 animate-pulse">
            ▍ streaming output...
          </div>
        )}
      </div>

      {footer}
    </div>
  );
}
