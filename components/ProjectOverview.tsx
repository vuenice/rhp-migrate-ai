"use client";

import React, { useMemo, useState, useEffect } from "react";
import {
  FolderGit2,
  Sparkles,
  Play,
  Layers,
  CheckCircle2,
  AlertTriangle,
  ArrowRight,
  RefreshCw,
  Search,
  Zap,
  Square,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  ExternalLink,
  Brain,
  AlertCircle,
  FileCode2,
  ChevronsDownUp,
  ChevronsUpDown,
  BookOpen,
  X,
} from "lucide-react";

import { FileItem, ActiveRulesResponse } from "@/types/workbench";

// ---------------------------------------------------------------------------
// Type Definitions
// ---------------------------------------------------------------------------

export type StepState = "done" | "running" | "queued" | "issues" | "healed";

export interface DiagnosticItem {
  code: string;
  line: number;
  column: number;
  severity: "error" | "warning";
  message: string;
  beforeSnippet?: string;
  afterSnippet?: string;
}

export interface FileReport {
  filePath: string;
  psr4?: string;
  errorCount: number;
  warningCount: number;
  diagnostics: DiagnosticItem[];
}

export interface StepInfo {
  stepNumber: number;
  stageLabel: string;
  title: string;
  subtitle: string;
  isAi: boolean;
  status: StepState;
  statusText: string;
  command: string;
  exitCodeText: string;
  exitCodeOk: boolean;
  duration: string;
  description: string;
  totalFiles: number;
  flaggedFilesCount: number;
  files: FileReport[];
  aiLogs?: Array<{
    id: string;
    unitName: string;
    filePath: string;
    model: string;
    latency: string;
    tokens: number;
    cost: string;
    whyUnsuccessful: string;
    diffBefore: string;
    diffAfter: string;
    heuristicRule: string;
  }>;
}

export interface PipelineMetrics {
  totalScanned: number;
  flaggedFiles: number;
  astEdits: number;
  aiCalls: number;
}

// ---------------------------------------------------------------------------
// Initial Step Data
// ---------------------------------------------------------------------------

const INITIAL_STEPS: StepInfo[] = [
  {
    stepNumber: 1,
    stageLabel: "STAGE 1",
    title: "1. rhp migrate",
    subtitle: "Whole Project",
    isAi: false,
    status: "queued",
    statusText: "Queued",
    command: "rhp migrate . --format=json",
    exitCodeText: "Pending",
    exitCodeOk: true,
    duration: "Pending",
    description:
      "Deterministic AST and regex transformations executed across all project files simultaneously without AI overhead.",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
  {
    stepNumber: 2,
    stageLabel: "STAGE 1 · AI",
    title: "2. AI Migrate Healer",
    subtitle: "Root-Cause Analysis",
    isAi: true,
    status: "queued",
    statusText: "Queued",
    command: "rhp-migrate-ai heal --stage=migrate --files=failing",
    exitCodeText: "Awaiting Step 1",
    exitCodeOk: true,
    duration: "Pending",
    description:
      "Targeted LLM reasoning invoked strictly on files that failed Step 1. Pinpoints why migration was unsuccessful and repairs them.",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
  {
    stepNumber: 3,
    stageLabel: "STAGE 2",
    title: "3. rhp lint",
    subtitle: "Whole Project (--fix)",
    isAi: false,
    status: "queued",
    statusText: "Queued",
    command: "rhp lint . --format=json --fix",
    exitCodeText: "Awaiting Step 2",
    exitCodeOk: true,
    duration: "Pending",
    description:
      "Executes native linter across all project files to enforce casing, strict types, and RHP code style conventions.",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
  {
    stepNumber: 4,
    stageLabel: "STAGE 2 · AI",
    title: "4. AI Lint Healer",
    subtitle: "Strict Types & Casing",
    isAi: true,
    status: "queued",
    statusText: "Queued",
    command: "rhp-migrate-ai heal --stage=lint --files=failing",
    exitCodeText: "Awaiting Step 3",
    exitCodeOk: true,
    duration: "Pending",
    description:
      "AI explains why lint standards were violated and performs contract-safe method renaming and strict parameter specialization.",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
  {
    stepNumber: 5,
    stageLabel: "STAGE 3",
    title: "5. rhp build",
    subtitle: "AOT Compiler Check",
    isAi: false,
    status: "queued",
    statusText: "Queued",
    command: "rhp build . --format=json",
    exitCodeText: "Awaiting Step 4",
    exitCodeOk: true,
    duration: "Pending",
    description:
      "Runs ahead-of-time (AOT) type checking and compilation across all modules using native compiler binary.",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
  {
    stepNumber: 6,
    stageLabel: "STAGE 3 · AI",
    title: "6. AI Compiler Healer",
    subtitle: "AOT Type Contracts",
    isAi: true,
    status: "queued",
    statusText: "Queued",
    command: "rhp-migrate-ai heal --stage=build",
    exitCodeText: "Awaiting Step 5",
    exitCodeOk: true,
    duration: "Pending",
    description:
      "Compiler healing loop. If Step 5 builds with 0 errors, AI healing is automatically bypassed with zero token overhead.",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
];

const SIMULATED_STEPS: StepInfo[] = [
  {
    ...INITIAL_STEPS[0],
    status: "issues",
    statusText: "2 flagged",
    exitCodeText: "1 (Diagnostics found)",
    exitCodeOk: false,
    duration: "1.42s",
    totalFiles: 28,
    flaggedFilesCount: 2,
    files: [
      {
        filePath: "app/Services/PaymentService.php",
        psr4: "App\\Services\\PaymentService",
        errorCount: 1,
        warningCount: 1,
        diagnostics: [
          {
            code: "RHP-SYN-001",
            line: 42,
            column: 15,
            severity: "error",
            message:
              "Parse error: unexpected token 'eval' — dynamic code evaluation is not supported in AOT compilation.",
            beforeSnippet:
              '- public function calculateFee(float $amount) {\n-     return eval("return \\$amount * 0.05;");\n- }',
            afterSnippet:
              "+ public function calculateFee(float $amount): float {\n+     return $amount * 0.05;\n+ }",
          },
          {
            code: "RHP-TYP-003",
            line: 78,
            column: 9,
            severity: "warning",
            message:
              "Parameter $amount has no type hint. Expected explicit (float|int) in strict RHP mode.",
          },
        ],
      },
      {
        filePath: "app/Controllers/OrderController.php",
        psr4: "App\\Controllers\\OrderController",
        errorCount: 0,
        warningCount: 1,
        diagnostics: [
          {
            code: "RHP-TYP-001",
            line: 15,
            column: 4,
            severity: "warning",
            message:
              "Untyped array $orderItems detected. Dict specialized structure recommended.",
          },
        ],
      },
    ],
  },
  {
    ...INITIAL_STEPS[1],
    status: "healed",
    statusText: "2 healed",
    exitCodeText: "0 (Clean)",
    exitCodeOk: true,
    duration: "2.10s",
    totalFiles: 2,
    flaggedFilesCount: 2,
    aiLogs: [
      {
        id: "turn-1",
        unitName: "PaymentService::calculateFee",
        filePath: "app/Services/PaymentService.php",
        model: "gemini-2.5-pro",
        latency: "1.4s",
        tokens: 620,
        cost: "$0.0035",
        whyUnsuccessful:
          "The native deterministic `rhp migrate` tool could not safely rewrite dynamic `eval()` execution without semantic understanding of the mathematical formula. The AI engine diagnosed the eval arithmetic string, extracted static multiplier logic, and injected strict float parameter types.",
        diffBefore:
          '- public function calculateFee(float $amount) {\n-     return eval("return \\$amount * 0.05;");\n- }',
        diffAfter:
          "+ public function calculateFee(float $amount): float {\n+     return $amount * 0.05;\n+ }",
        heuristicRule: "RHP-SYN-007 & RHP-UNSUP-001",
      },
    ],
  },
  {
    ...INITIAL_STEPS[2],
    status: "issues",
    statusText: "2 flagged",
    exitCodeText: "1 (Diagnostics found)",
    exitCodeOk: false,
    duration: "0.85s",
    totalFiles: 28,
    flaggedFilesCount: 2,
    files: [
      {
        filePath: "app/Controllers/PostController.php",
        psr4: "App\\Controllers\\PostController",
        errorCount: 0,
        warningCount: 2,
        diagnostics: [
          {
            code: "RHP-LNT-001",
            line: 24,
            column: 12,
            severity: "warning",
            message: "Missing explicit parameter type hint $request on public method store().",
            beforeSnippet: "- public function store($request) {",
            afterSnippet: "+ public function store(Request $request): Response {",
          },
          {
            code: "RHP-LNT-004",
            line: 42,
            column: 8,
            severity: "warning",
            message: "Non-standard method naming casing find_by_slug should use camelCase findBySlug.",
          },
        ],
      },
    ],
  },
  {
    ...INITIAL_STEPS[3],
    status: "healed",
    statusText: "1 healed",
    exitCodeText: "0 (Clean)",
    exitCodeOk: true,
    duration: "1.20s",
    totalFiles: 2,
    flaggedFilesCount: 2,
    aiLogs: [
      {
        id: "turn-2",
        unitName: "PostController::store",
        filePath: "app/Controllers/PostController.php",
        model: "gemini-2.5-pro",
        latency: "1.2s",
        tokens: 410,
        cost: "$0.0022",
        whyUnsuccessful:
          "Static AST analysis shows calls to `$request->validated()`, confirming it requires a typed `Request` facade injection and a return type of `Response`.",
        diffBefore:
          "- public function store($request) {\n-     $data = $request->all();\n- }",
        diffAfter:
          "+ public function store(Request $request): Response {\n+     dict<string, mixed> $data = $request->validated();\n+ }",
        heuristicRule: "RHP-TYP-003",
      },
    ],
  },
  {
    ...INITIAL_STEPS[4],
    status: "done",
    statusText: "Clean",
    exitCodeText: "0 (Clean)",
    exitCodeOk: true,
    duration: "2.85s",
    totalFiles: 28,
    flaggedFilesCount: 0,
    files: [],
  },
  {
    ...INITIAL_STEPS[5],
    status: "done",
    statusText: "Bypassed (0 errs)",
    exitCodeText: "0 (Zero-token bypass)",
    exitCodeOk: true,
    duration: "0.00s",
    totalFiles: 0,
    flaggedFilesCount: 0,
    files: [],
  },
];

const DEFAULT_HEURISTICS = [
  {
    id: "RHP-SYN-007",
    category: "Syntax",
    title: "Prefix-Typed Variable Declarations",
    rule: "Always emit C/Java-style prefix types (string $html = ...;). Never emit TypeScript colon typing ($html: string).",
  },
  {
    id: "RHP-TYP-003",
    category: "Type System",
    title: "Array Polymorphism Disambiguation",
    rule: "Sequential arrays become list<T> or T[]. Associative string-keyed maps become dict<string, T>. Never leave heterogeneous PHP arrays untyped.",
  },
  {
    id: "RHP-MEM-002",
    category: "Pipeline",
    title: "Whole-Project Deterministic First",
    rule: "Never call AI on clean files. Only files with exit code > 0 or diagnostics in rhp migrate, rhp lint, or rhp build receive LLM attention.",
  },
  {
    id: "RHP-UNSUP-001",
    category: "Unsupported",
    title: "No Runtime Reflection or Eval",
    rule: "Replace ReflectionClass and eval() with constructor dependency injection or typed static registries.",
  },
];

const FILES_PER_PAGE = 10;

interface ProjectOverviewProps {
  workspaceId: string;
  projectName?: string;
  files: FileItem[];
  onSelectFile: (file: FileItem) => void;
  onStartMigration: (preferredFile?: FileItem) => void;
  onBatchMigrate: () => void;
  onStopBatchMigrate?: () => void;
  isBatchMigrating: boolean;
  batchProgress?: { current: number; total: number; currentFile: string };
  onRefreshTree: () => void;
  onNewProject: () => void;
  hasManifest?: boolean | null;
  onInitManifest?: () => Promise<boolean | void>;
  isInitializingManifest?: boolean;
  pipelineSteps?: StepInfo[] | null;
  pipelineMetrics?: PipelineMetrics | null;
}

export function ProjectOverview({
  workspaceId,
  projectName,
  files,
  onSelectFile,
  onBatchMigrate,
  onStopBatchMigrate,
  isBatchMigrating,
  batchProgress,
  hasManifest,
  onInitManifest,
  isInitializingManifest,
  pipelineSteps,
  pipelineMetrics,
}: ProjectOverviewProps) {
  const [selectedStepIndex, setSelectedStepIndex] = useState<number>(0);
  const [activeTab, setActiveTab] = useState<"errors" | "ai_logs">("errors");

  // Scalable filtering & pagination for 100+ issues
  const [issueSearch, setIssueSearch] = useState<string>("");
  const [severityFilter, setSeverityFilter] = useState<"all" | "error" | "warning">("all");
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [expandedFiles, setExpandedFiles] = useState<Record<string, boolean>>({});

  const [activeHeuristics, setActiveHeuristics] = useState(DEFAULT_HEURISTICS);
  const [isLearningsDrawerOpen, setIsLearningsDrawerOpen] = useState<boolean>(false);
  const [steps, setSteps] = useState<StepInfo[]>(
    pipelineSteps && pipelineSteps.length > 0 ? pipelineSteps : INITIAL_STEPS
  );
  const [isSimulating, setIsSimulating] = useState<boolean>(false);

  // Sync live pipeline steps from parent SSE stream
  useEffect(() => {
    if (pipelineSteps && pipelineSteps.length > 0) {
      setSteps(pipelineSteps);
      const runningIdx = pipelineSteps.findIndex((s) => s.status === "running");
      if (runningIdx >= 0) {
        setSelectedStepIndex(runningIdx);
      }
      const current = pipelineSteps[runningIdx >= 0 ? runningIdx : selectedStepIndex];
      if (current?.files?.length) {
        setExpandedFiles((prev) => {
          const firstPath = current.files[0].filePath;
          if (prev[firstPath] === undefined) {
            return { ...prev, [firstPath]: true };
          }
          return prev;
        });
      }
    }
  }, [pipelineSteps]);

  // Flatten files
  const allFiles = useMemo(() => {
    const list: FileItem[] = [];
    const traverse = (items: FileItem[]) => {
      for (const item of items) {
        if (item.type === "file") list.push(item);
        if (item.children) traverse(item.children);
      }
    };
    traverse(files);
    return list;
  }, [files]);

  const phpFiles = useMemo(() => {
    return allFiles.filter(
      (f) =>
        f.name.endsWith(".php") ||
        f.name.endsWith(".phtml") ||
        f.name.includes(".blade.php")
    );
  }, [allFiles]);

  const stats = useMemo(() => {
    const totalPhp = phpFiles.length;
    const warnings = phpFiles.filter((f) => f.status === "warning").length;
    return { totalPhp, warnings };
  }, [phpFiles]);

  useEffect(() => {
    let isCancelled = false;
    const fetchHeuristics = async () => {
      try {
        const res = await fetch(
          `/api/rules/active?workspace_id=${encodeURIComponent(workspaceId)}`
        );
        if (res.ok) {
          const data: ActiveRulesResponse = await res.json();
          if (!isCancelled && data.heuristics && data.heuristics.length > 0) {
            const mapped = data.heuristics.map((h, i) => ({
              id: `RHP-HEUR-${String(i + 1).padStart(3, "0")}`,
              category: "Heuristic",
              title: h.split(":")[0]?.replace(/\*\*/g, "") || "Learned Rule",
              rule: h.split(":")[1]?.trim() || h,
            }));
            setActiveHeuristics(mapped);
          }
        }
      } catch {
        // Fallback preset
      }
    };
    fetchHeuristics();
    return () => {
      isCancelled = true;
    };
  }, [workspaceId]);

  const activeStep = steps[selectedStepIndex] || steps[0];

  const handleSelectStep = (idx: number) => {
    setSelectedStepIndex(idx);
    setCurrentPage(1);
    setIssueSearch("");
    setSeverityFilter("all");
    if (steps[idx]?.isAi && steps[idx]?.aiLogs?.length) {
      setActiveTab("ai_logs");
    } else {
      setActiveTab("errors");
    }
  };

  // Filtered files & diagnostics (handles 100+ issues cleanly)
  const filteredFiles = useMemo(() => {
    const query = issueSearch.trim().toLowerCase();
    return activeStep.files
      .map((fileGroup) => {
        const matchingDiags = fileGroup.diagnostics.filter((d) => {
          const matchesSeverity =
            severityFilter === "all" || d.severity === severityFilter;
          const matchesQuery =
            !query ||
            fileGroup.filePath.toLowerCase().includes(query) ||
            d.message.toLowerCase().includes(query) ||
            d.code.toLowerCase().includes(query);
          return matchesSeverity && matchesQuery;
        });

        const fileNameMatches = query && fileGroup.filePath.toLowerCase().includes(query);
        if (matchingDiags.length === 0 && !fileNameMatches) return null;
        if (severityFilter !== "all" && matchingDiags.length === 0) return null;

        return {
          ...fileGroup,
          diagnostics: matchingDiags,
          errorCount: matchingDiags.filter((d) => d.severity === "error").length,
          warningCount: matchingDiags.filter((d) => d.severity === "warning").length,
        };
      })
      .filter(Boolean) as FileReport[];
  }, [activeStep.files, issueSearch, severityFilter]);

  const totalCounts = useMemo(() => {
    let errors = 0;
    let warnings = 0;
    for (const f of activeStep.files) {
      for (const d of f.diagnostics) {
        if (d.severity === "error") errors++;
        else warnings++;
      }
    }
    return { errors, warnings, total: errors + warnings };
  }, [activeStep.files]);

  const totalPages = Math.max(1, Math.ceil(filteredFiles.length / FILES_PER_PAGE));
  const paginatedFiles = useMemo(() => {
    const start = (currentPage - 1) * FILES_PER_PAGE;
    return filteredFiles.slice(start, start + FILES_PER_PAGE);
  }, [filteredFiles, currentPage]);

  const toggleAccordion = (path: string) => {
    setExpandedFiles((prev) => ({
      ...prev,
      [path]: !prev[path],
    }));
  };

  const setAllExpanded = (expand: boolean) => {
    const next: Record<string, boolean> = {};
    for (const f of paginatedFiles) {
      next[f.filePath] = expand;
    }
    setExpandedFiles((prev) => ({ ...prev, ...next }));
  };

  const handleOpenFile = (path: string) => {
    const found = allFiles.find((f) => f.path === path);
    if (found) {
      onSelectFile(found);
    } else {
      const name = path.split("/").pop() || path;
      onSelectFile({
        name,
        path,
        type: "file",
        status: "warning",
      });
    }
  };

  const simulateRun = () => {
    if (isSimulating) return;
    setIsSimulating(true);

    const clone = INITIAL_STEPS.map((s) => ({
      ...s,
      status: "queued" as StepState,
      statusText: "Queued",
    }));
    clone[0].status = "running";
    clone[0].statusText = "Running";
    setSteps(clone);
    setSelectedStepIndex(0);

    let curr = 0;
    const interval = setInterval(() => {
      curr++;
      if (curr < 6) {
        setSteps((prev) => {
          const next = [...prev];
          next[curr - 1] = {
            ...SIMULATED_STEPS[curr - 1],
          };
          next[curr] = {
            ...next[curr],
            status: "running",
            statusText: "Running",
          };
          return next;
        });
        setSelectedStepIndex(curr);
      } else {
        setSteps((prev) => {
          const next = [...prev];
          next[5] = {
            ...SIMULATED_STEPS[5],
          };
          return next;
        });
        setExpandedFiles({
          "app/Services/PaymentService.php": true,
          "app/Controllers/PostController.php": true,
        });
        setIsSimulating(false);
        clearInterval(interval);
      }
    }, 1200);
  };

  const getStatusDot = (status: StepState) => {
    switch (status) {
      case "running":
        return <span className="w-2 h-2 rounded-full bg-sky-400 animate-pulse" />;
      case "issues":
        return <span className="w-2 h-2 rounded-full bg-amber-400" />;
      case "healed":
      case "done":
        return <span className="w-2 h-2 rounded-full bg-emerald-400" />;
      default:
        return <span className="w-2 h-2 rounded-full bg-neutral-600" />;
    }
  };

  return (
    <div className="flex-1 flex flex-col h-full bg-[#0b0d12] text-neutral-200 overflow-y-auto font-sans">
      <div className="max-w-[1520px] w-full mx-auto p-6 space-y-6">
        {/* ------------------------------------------------------------------- */}
        {/* 1. CLEAN HEADER & METRICS                                           */}
        {/* ------------------------------------------------------------------- */}
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
          <div className="lg:col-span-3 p-5 rounded-xl bg-[#11131a] border border-neutral-800/80">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-1.5 max-w-2xl">
                {(hasManifest !== false || projectName) && (
                  <div className="flex items-center gap-2.5 text-xs text-neutral-400 font-mono">
                    {hasManifest !== false && (
                      <span className="text-neutral-500">rhp.toml active</span>
                    )}
                    {projectName && (
                      <span className="text-neutral-400 flex items-center gap-1">
                        {hasManifest !== false && "·"} <FolderGit2 className="h-3 w-3 text-neutral-400" /> {projectName}
                      </span>
                    )}
                  </div>
                )}

                <h1 className="text-xl font-semibold tracking-tight text-neutral-100">
                  Migrate PHP to RHP
                </h1>
                <p className="text-[13px] text-neutral-400 leading-relaxed">
                  Deterministic CLI tools (<code className="text-neutral-300 bg-neutral-800/80 px-1.5 py-0.5 rounded text-xs font-mono">rhp migrate</code>,{" "}
                  <code className="text-neutral-300 bg-neutral-800/80 px-1.5 py-0.5 rounded text-xs font-mono">rhp lint</code>,{" "}
                  <code className="text-neutral-300 bg-neutral-800/80 px-1.5 py-0.5 rounded text-xs font-mono">rhp build</code>) run across the whole project first. AI is invoked only on files with errors or warnings.
                </p>
              </div>

              {/* Action Buttons */}
              <div className="flex items-center gap-2.5 shrink-0">
                <button
                  type="button"
                  onClick={onBatchMigrate}
                  disabled={isBatchMigrating}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-xs transition-colors disabled:opacity-50 cursor-pointer"
                >
                  {isBatchMigrating ? (
                    <>
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>
                        Migrating ({batchProgress?.current || 0}/{batchProgress?.total || 6})...
                      </span>
                    </>
                  ) : (
                    <>
                      <Zap className="h-3.5 w-3.5" />
                      <span>Migrate Project</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </>
                  )}
                </button>

                <button
                  type="button"
                  onClick={simulateRun}
                  disabled={isSimulating || isBatchMigrating}
                  className="px-3.5 py-2 rounded-lg bg-neutral-800/90 hover:bg-neutral-800 border border-neutral-700/80 text-neutral-300 text-xs font-medium transition-colors cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Play className="h-3 w-3 text-neutral-400" />
                  <span>{isSimulating ? "Simulating..." : "Simulate"}</span>
                </button>

                {isBatchMigrating && onStopBatchMigrate && (
                  <button
                    type="button"
                    onClick={onStopBatchMigrate}
                    className="flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-neutral-800 hover:bg-neutral-700 border border-neutral-700 text-rose-400 text-xs font-medium transition-colors cursor-pointer"
                  >
                    <Square className="h-3 w-3 fill-rose-400" />
                    <span>Stop</span>
                  </button>
                )}
              </div>
            </div>

            {/* Missing rhp.toml Scaffolding Alert (Restored) */}
            {hasManifest === false && (
              <div className="mt-4 p-3.5 rounded-xl border border-amber-500/30 bg-amber-950/20 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 text-xs text-amber-200">
                  <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                  <span>
                    <strong>Project manifest (<code>rhp.toml</code>) is missing:</strong> Single-file migration (<code className="font-mono text-amber-300">rhp migrate --file=...</code>) strictly requires an <code className="font-mono">rhp.toml</code> manifest at the project root to map PSR-4 namespaces. Whole-project migration runs directly.
                  </span>
                </div>
                {onInitManifest && (
                  <button
                    type="button"
                    onClick={() => onInitManifest()}
                    disabled={isInitializingManifest}
                    className="px-3.5 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-200 font-medium text-xs transition-colors shrink-0 flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
                  >
                    {isInitializingManifest ? (
                      <>
                        <RefreshCw className="h-3.5 w-3.5 animate-spin text-amber-300" />
                        <span>Initializing...</span>
                      </>
                    ) : (
                      <>
                        <Sparkles className="h-3.5 w-3.5 text-amber-300" />
                        <span>Initialize rhp.toml</span>
                      </>
                    )}
                  </button>
                )}
              </div>
            )}
          </div>

          {/* Quick Metrics */}
          <div className="grid grid-cols-2 gap-3 lg:col-span-1">
            <div className="p-3.5 rounded-xl bg-[#11131a] border border-neutral-800/80 flex flex-col justify-between">
              <span className="text-[11px] text-neutral-500">Total Scanned</span>
              <div className="text-xl font-semibold font-mono text-neutral-100 mt-1">
                {pipelineMetrics?.totalScanned ?? stats.totalPhp}
              </div>
              <span className="text-[11px] text-neutral-500 mt-1">PHP files</span>
            </div>
            <div className="p-3.5 rounded-xl bg-[#11131a] border border-neutral-800/80 flex flex-col justify-between">
              <span className="text-[11px] text-neutral-500">Flagged Files</span>
              <div className="text-xl font-semibold font-mono text-amber-400 mt-1">
                {pipelineMetrics?.flaggedFiles ?? stats.warnings}
              </div>
              <span className="text-[11px] text-neutral-500 mt-1">Targeted AI</span>
            </div>
            <div className="p-3.5 rounded-xl bg-[#11131a] border border-neutral-800/80 flex flex-col justify-between">
              <span className="text-[11px] text-neutral-500">AST Edits</span>
              <div className="text-xl font-semibold font-mono text-neutral-100 mt-1">
                {pipelineMetrics?.astEdits ?? 0}
              </div>
              <span className="text-[11px] text-neutral-500 mt-1">Deterministic</span>
            </div>
            <div className="p-3.5 rounded-xl bg-[#11131a] border border-neutral-800/80 flex flex-col justify-between">
              <span className="text-[11px] text-neutral-500">Cost Saved</span>
              <div className="text-xl font-semibold font-mono text-emerald-400 mt-1">
                {pipelineMetrics && pipelineMetrics.totalScanned > 0
                  ? `${Math.max(0, Math.round(((pipelineMetrics.totalScanned - pipelineMetrics.flaggedFiles) / pipelineMetrics.totalScanned) * 100))}%`
                  : "—"}
              </div>
              <span className="text-[11px] text-neutral-500 mt-1">vs eager AI</span>
            </div>
          </div>
        </div>

        {/* ------------------------------------------------------------------- */}
        {/* 2. 6-STEP PIPELINE RAIL + LEARNINGS BUTTON ABOVE IT                 */}
        {/* ------------------------------------------------------------------- */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-medium text-neutral-300">
              <Layers className="w-3.5 h-3.5 text-neutral-400" />
              <span>Pipeline Steps (6 Steps)</span>
              <span className="text-neutral-500 font-normal">· Click any step to inspect</span>
            </div>
            <div className="flex items-center gap-4">
              <div className="hidden sm:flex items-center gap-4 text-[11px] text-neutral-500">
                <span className="flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" /> Clean / Healed
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-400" /> Issues
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-sky-400" /> Running
                </span>
              </div>

              <button
                type="button"
                onClick={() => setIsLearningsDrawerOpen(true)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#11131a] hover:bg-neutral-800 border border-neutral-800 text-xs font-medium text-neutral-200 transition-colors cursor-pointer"
              >
                <BookOpen className="w-3.5 h-3.5 text-neutral-400" />
                <span>Learnings</span>
                <span className="text-[11px] font-mono text-neutral-500">
                  ({activeHeuristics.length})
                </span>
              </button>
            </div>
          </div>

          <div className="bg-[#11131a] border border-neutral-800/80 rounded-xl p-4">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-6 gap-2.5">
              {steps.map((step, idx) => {
                const isSelected = selectedStepIndex === idx;
                return (
                  <button
                    key={step.stepNumber}
                    type="button"
                    onClick={() => handleSelectStep(idx)}
                    className={`p-3 rounded-lg border text-left transition-colors cursor-pointer ${
                      isSelected
                        ? "bg-neutral-800/80 border-neutral-500"
                        : "bg-[#0d0f15] border-neutral-800/80 hover:border-neutral-700"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[10px] font-mono mb-1.5">
                      <span className="text-neutral-500">{step.stageLabel}</span>
                      <span className="inline-flex items-center gap-1.5 text-neutral-300">
                        {getStatusDot(step.status)}
                        <span>{step.statusText}</span>
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-neutral-100 truncate">
                      {step.title}
                    </div>
                    <div className="text-[11px] text-neutral-500 mt-0.5 truncate">
                      {step.subtitle}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* ------------------------------------------------------------------- */}
        {/* 3. FULL-WIDTH STEP OUTPUT FEED                                      */}
        {/* ------------------------------------------------------------------- */}
        <div className="bg-[#11131a] border border-neutral-800/80 rounded-xl overflow-hidden flex flex-col w-full">
          {/* Step Header & Tabs */}
          <div className="p-5 border-b border-neutral-800/80 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1 max-w-2xl">
                <div className="flex items-center gap-2 text-xs font-mono text-neutral-400">
                  <span>STEP {activeStep.stepNumber} OF 6</span>
                  <span>·</span>
                  <span>{activeStep.duration}</span>
                </div>
                <h2 className="text-base font-semibold text-neutral-100">
                  {activeStep.title}
                </h2>
                <p className="text-[13px] text-neutral-400 leading-relaxed">
                  {activeStep.description}
                </p>
              </div>

              {/* Clean Segmented Tabs */}
              <div className="flex items-center bg-[#0b0d12] p-1 rounded-lg border border-neutral-800 text-xs">
                <button
                  type="button"
                  onClick={() => setActiveTab("errors")}
                  className={`px-3 py-1.5 rounded-md transition-colors cursor-pointer ${
                    activeTab === "errors"
                      ? "bg-neutral-800 text-neutral-100 font-medium"
                      : "text-neutral-400 hover:text-neutral-200"
                  }`}
                >
                  Output &amp; Issues ({totalCounts.total})
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("ai_logs")}
                  className={`px-3 py-1.5 rounded-md transition-colors cursor-pointer ${
                    activeTab === "ai_logs"
                      ? "bg-neutral-800 text-neutral-100 font-medium"
                      : "text-neutral-400 hover:text-neutral-200"
                  }`}
                >
                  AI Reasoning ({activeStep.aiLogs?.length || 0})
                </button>
              </div>
            </div>

            {/* Command Strip */}
            <div className="px-3 py-2 rounded-lg bg-[#090b10] border border-neutral-800/80 flex items-center justify-between text-xs font-mono">
              <div className="flex items-center gap-2 text-neutral-300 truncate">
                <span className="text-neutral-500">$</span>
                <span>{activeStep.command}</span>
              </div>
              <span
                className={`text-[11px] shrink-0 ${
                  activeStep.exitCodeOk ? "text-emerald-400" : "text-amber-400"
                }`}
              >
                exit {activeStep.exitCodeText}
              </span>
            </div>
          </div>

          {/* TAB 1: SCALABLE ISSUES LIST */}
          {activeTab === "errors" && (
            <div className="flex-1 flex flex-col">
              {activeStep.files.length > 0 && (
                <div className="px-5 py-3 border-b border-neutral-800/80 bg-[#0d0f15] flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2 flex-1 min-w-[200px]">
                    <div className="relative flex-1 max-w-xs">
                      <Search className="h-3.5 w-3.5 text-neutral-500 absolute left-2.5 top-2" />
                      <input
                        type="text"
                        value={issueSearch}
                        onChange={(e) => {
                          setIssueSearch(e.target.value);
                          setCurrentPage(1);
                        }}
                        placeholder="Filter by file, code, or message..."
                        className="w-full pl-8 pr-3 py-1.5 rounded-md bg-[#11131a] border border-neutral-800 text-xs text-neutral-200 placeholder-neutral-500 focus:outline-none focus:border-neutral-600"
                      />
                    </div>

                    <div className="flex items-center gap-1 text-xs">
                      <button
                        type="button"
                        onClick={() => {
                          setSeverityFilter("all");
                          setCurrentPage(1);
                        }}
                        className={`px-2.5 py-1 rounded-md cursor-pointer transition-colors ${
                          severityFilter === "all"
                            ? "bg-neutral-800 text-neutral-100"
                            : "text-neutral-400 hover:text-neutral-200"
                        }`}
                      >
                        All ({totalCounts.total})
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setSeverityFilter("error");
                          setCurrentPage(1);
                        }}
                        className={`px-2.5 py-1 rounded-md cursor-pointer transition-colors ${
                          severityFilter === "error"
                            ? "bg-neutral-800 text-rose-400"
                            : "text-neutral-400 hover:text-rose-300"
                        }`}
                      >
                        Errors ({totalCounts.errors})
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setSeverityFilter("warning");
                          setCurrentPage(1);
                        }}
                        className={`px-2.5 py-1 rounded-md cursor-pointer transition-colors ${
                          severityFilter === "warning"
                            ? "bg-neutral-800 text-amber-400"
                            : "text-neutral-400 hover:text-amber-300"
                        }`}
                      >
                        Warnings ({totalCounts.warnings})
                      </button>
                    </div>
                  </div>

                  <div className="flex items-center gap-1 text-[11px] text-neutral-400">
                    <button
                      type="button"
                      onClick={() => setAllExpanded(true)}
                      className="px-2 py-1 rounded hover:bg-neutral-800 hover:text-neutral-200 flex items-center gap-1 cursor-pointer"
                    >
                      <ChevronsUpDown className="h-3 w-3" />
                      <span>Expand</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setAllExpanded(false)}
                      className="px-2 py-1 rounded hover:bg-neutral-800 hover:text-neutral-200 flex items-center gap-1 cursor-pointer"
                    >
                      <ChevronsDownUp className="h-3 w-3" />
                      <span>Collapse</span>
                    </button>
                  </div>
                </div>
              )}

              {paginatedFiles.length === 0 ? (
                <div className="p-10 text-center space-y-1.5">
                  <CheckCircle2 className="h-6 w-6 text-emerald-400 mx-auto opacity-80" />
                  <div className="text-sm font-medium text-neutral-200">
                    {activeStep.files.length === 0
                      ? activeStep.status === "queued"
                        ? "Step queued — click Migrate Project to run"
                        : "No diagnostics in this step"
                      : "No matching issues"}
                  </div>
                  <p className="text-xs text-neutral-500">
                    {activeStep.files.length === 0
                      ? activeStep.status === "queued"
                        ? "Or click Simulate to preview the 6-step flow."
                        : "Clean pass — no files required healing."
                      : "Try clearing your search or severity filter."}
                  </p>
                </div>
              ) : (
                <div className="divide-y divide-neutral-800/80">
                  {paginatedFiles.map((fileGroup) => {
                    const isExpanded = Boolean(expandedFiles[fileGroup.filePath]);
                    const issueCount =
                      fileGroup.errorCount + fileGroup.warningCount;

                    return (
                      <div key={fileGroup.filePath} className="bg-[#11131a]">
                        <div
                          onClick={() => toggleAccordion(fileGroup.filePath)}
                          className="px-5 py-3 flex items-center justify-between gap-3 hover:bg-neutral-800/40 cursor-pointer transition-colors"
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            {isExpanded ? (
                              <ChevronDown className="h-4 w-4 text-neutral-500 shrink-0" />
                            ) : (
                              <ChevronRight className="h-4 w-4 text-neutral-500 shrink-0" />
                            )}
                            <FileCode2 className="h-4 w-4 text-neutral-400 shrink-0" />
                            <span className="font-mono text-xs font-medium text-neutral-100 truncate">
                              {fileGroup.filePath}
                            </span>
                            <span className="text-[11px] font-mono text-neutral-500 shrink-0">
                              ({issueCount})
                            </span>
                          </div>

                          <div className="flex items-center gap-3 shrink-0 text-[11px] font-mono">
                            {fileGroup.errorCount > 0 && (
                              <span className="text-rose-400">
                                {fileGroup.errorCount} err
                              </span>
                            )}
                            {fileGroup.warningCount > 0 && (
                              <span className="text-amber-400">
                                {fileGroup.warningCount} warn
                              </span>
                            )}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                handleOpenFile(fileGroup.filePath);
                              }}
                              className="text-neutral-400 hover:text-neutral-100 flex items-center gap-1 cursor-pointer pl-2"
                            >
                              <span>Open</span>
                              <ExternalLink className="h-3 w-3" />
                            </button>
                          </div>
                        </div>

                        {isExpanded && fileGroup.diagnostics.length > 0 && (
                          <div className="divide-y divide-neutral-800/50 bg-[#0d0f15] border-t border-neutral-800/60">
                            {fileGroup.diagnostics.map((diag, dIdx) => (
                              <div
                                key={dIdx}
                                className="pl-11 pr-5 py-3.5 space-y-2 hover:bg-neutral-900/40 transition-colors"
                              >
                                <div className="flex items-center justify-between gap-2 text-xs">
                                  <div className="flex items-center gap-2.5 font-mono">
                                    {diag.severity === "error" ? (
                                      <span className="inline-flex items-center gap-1 text-rose-400 text-[11px] font-medium">
                                        <AlertCircle className="h-3.5 w-3.5" />
                                        error
                                      </span>
                                    ) : (
                                      <span className="inline-flex items-center gap-1 text-amber-400 text-[11px] font-medium">
                                        <AlertTriangle className="h-3.5 w-3.5" />
                                        warning
                                      </span>
                                    )}
                                    <span className="text-neutral-300">
                                      Ln {diag.line}, Col {diag.column}
                                    </span>
                                    <span className="text-neutral-500">
                                      {diag.code}
                                    </span>
                                  </div>

                                  <button
                                    type="button"
                                    onClick={() => handleOpenFile(fileGroup.filePath)}
                                    className="text-[11px] font-mono text-neutral-500 hover:text-neutral-200 cursor-pointer"
                                  >
                                    Go to line →
                                  </button>
                                </div>

                                <p className="text-[13px] text-neutral-300 leading-relaxed max-w-3xl">
                                  {diag.message}
                                </p>

                                {diag.beforeSnippet && (
                                  <pre className="p-3 rounded-md bg-[#090b10] border border-neutral-800/70 text-xs font-mono overflow-x-auto leading-relaxed">
                                    <div className="text-rose-400/90">{diag.beforeSnippet}</div>
                                    {diag.afterSnippet && (
                                      <div className="text-emerald-400/90 mt-1">
                                        {diag.afterSnippet}
                                      </div>
                                    )}
                                  </pre>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {totalPages > 1 && (
                <div className="px-5 py-3 border-t border-neutral-800/80 bg-[#0d0f15] flex items-center justify-between text-xs text-neutral-400">
                  <span>
                    Page {currentPage} of {totalPages} ({filteredFiles.length} files)
                  </span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                      disabled={currentPage === 1}
                      className="p-1.5 rounded bg-neutral-800 hover:bg-neutral-700 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                      disabled={currentPage === totalPages}
                      className="p-1.5 rounded bg-neutral-800 hover:bg-neutral-700 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: AI REASONING & LLM LOGS */}
          {activeTab === "ai_logs" && (
            <div className="divide-y divide-neutral-800/80">
              {!activeStep.aiLogs || activeStep.aiLogs.length === 0 ? (
                <div className="p-10 text-center space-y-1.5">
                  <Brain className="h-6 w-6 text-neutral-500 mx-auto" />
                  <div className="text-sm font-medium text-neutral-200">
                    No AI logs for this step
                  </div>
                  <p className="text-xs text-neutral-500 max-w-md mx-auto">
                    This is a deterministic CLI step or had 0 failing files requiring AI healing.
                  </p>
                </div>
              ) : (
                activeStep.aiLogs.map((log) => (
                  <article key={log.id} className="p-6 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <span className="font-mono text-xs font-semibold text-neutral-100">
                          {log.unitName}
                        </span>
                        <span className="text-xs font-mono text-neutral-500">
                          {log.filePath}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 text-[11px] font-mono text-neutral-500">
                        <span>{log.model}</span>
                        <span>·</span>
                        <span>{log.latency}</span>
                        <span>·</span>
                        <span>{log.tokens} tok</span>
                      </div>
                    </div>

                    <div className="space-y-1.5 max-w-3xl">
                      <div className="text-xs font-medium text-neutral-400">
                        Why migration command was not successful
                      </div>
                      <p className="text-[13.5px] text-neutral-200 leading-relaxed">
                        {log.whyUnsuccessful}
                      </p>
                    </div>

                    <pre className="p-3.5 rounded-lg bg-[#090b10] border border-neutral-800/80 text-xs font-mono overflow-x-auto leading-relaxed">
                      <div className="text-rose-400/90">{log.diffBefore}</div>
                      <div className="text-emerald-400/90 mt-1">{log.diffAfter}</div>
                    </pre>

                    <div className="flex items-center justify-between text-xs text-neutral-500 font-mono pt-1">
                      <span>Rule: {log.heuristicRule}</span>
                      <span className="text-emerald-400">Verified ✓</span>
                    </div>
                  </article>
                ))
              )}
            </div>
          )}
        </div>
      </div>

      {/* ------------------------------------------------------------------- */}
      {/* LEARNINGS DRAWER                                                    */}
      {/* ------------------------------------------------------------------- */}
      {isLearningsDrawerOpen && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs"
          onClick={() => setIsLearningsDrawerOpen(false)}
        >
          <div
            className="w-full max-w-md bg-[#11131a] border-l border-neutral-800 h-full flex flex-col shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="p-5 border-b border-neutral-800/80 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-neutral-100 flex items-center gap-2">
                  <BookOpen className="w-4 h-4 text-neutral-400" />
                  <span>Learnings</span>
                  <span className="text-xs font-mono text-neutral-500">
                    ({activeHeuristics.length})
                  </span>
                </h3>
                <p className="text-xs text-neutral-500 mt-0.5">
                  System memory from <code className="text-neutral-400 font-mono">learnings.md</code>
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsLearningsDrawerOpen(false)}
                className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-100 hover:bg-neutral-800 transition-colors cursor-pointer"
                title="Close Learnings"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto divide-y divide-neutral-800/70">
              {activeHeuristics.map((h) => (
                <div
                  key={h.id}
                  className="p-5 space-y-1.5 hover:bg-neutral-800/20 transition-colors"
                >
                  <div className="flex items-center justify-between text-[11px] font-mono">
                    <span className="text-neutral-300 font-medium">{h.id}</span>
                    <span className="text-neutral-500">{h.category}</span>
                  </div>
                  <div className="text-[13px] font-medium text-neutral-100">
                    {h.title}
                  </div>
                  <p className="text-xs text-neutral-400 leading-relaxed">
                    {h.rule}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
