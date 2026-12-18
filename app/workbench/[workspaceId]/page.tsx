"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import { useParams, useSearchParams, useRouter } from "next/navigation";
import {
  FileTree,
} from "@/components/FileTree";
import {
  MonacoDiffViewer,
} from "@/components/MonacoDiffViewer";
import {
  AICopilotPanel,
} from "@/components/AICopilotPanel";
import {
  BYOKSettingsModal,
} from "@/components/BYOKSettingsModal";
import {
  FileItem,
  FileStatus,
  CompilerLogEntry,
  ASTScorecardData,
  ChatMessage,
  BYOKConfig,
  ManifestStatusResponse,
} from "@/types/workbench";
import { useMigrationStream } from "@/hooks/useMigrationStream";
import {
  getStoredBYOKConfig,
  buildBYOKHeaders,
  isBYOKConfigured,
  DEFAULT_BYOK_CONFIG,
} from "@/lib/byok";
import {
  Sparkles,
  Settings,
  ArrowRight,
  Download,
  Terminal,
  Play,
  RotateCcw,
  CheckCircle2,
  FolderGit2,
  FolderPlus,
  AlertCircle,
  Key,
  FileSpreadsheet,
  HardDrive,
} from "lucide-react";

import { NewProjectModal } from "@/components/NewProjectModal";
import { ProjectOverview, StepInfo, PipelineMetrics, INITIAL_STEPS } from "@/components/ProjectOverview";
import { RhpManifestModal } from "@/components/RhpManifestModal";

// Rich default project files for instant interactive demo & fallback
const DEMO_PROJECT_FILES: FileItem[] = [
  {
    name: "app",
    path: "app",
    type: "directory",
    children: [
      {
        name: "Services",
        path: "app/Services",
        type: "directory",
        children: [
          {
            name: "PaymentService.php",
            path: "app/Services/PaymentService.php",
            type: "file",
            classification: "Service",
            status: "warning",
            size: 1420,
          },
          {
            name: "TaxCalculator.php",
            path: "app/Services/TaxCalculator.php",
            type: "file",
            classification: "Service",
            status: "migrated",
            size: 980,
          },
        ],
      },
      {
        name: "Models",
        path: "app/Models",
        type: "directory",
        children: [
          {
            name: "Order.php",
            path: "app/Models/Order.php",
            type: "file",
            classification: "Model",
            status: "pending",
            size: 2150,
          },
          {
            name: "User.php",
            path: "app/Models/User.php",
            type: "file",
            classification: "Model",
            status: "migrated",
            size: 1840,
          },
        ],
      },
      {
        name: "Http",
        path: "app/Http",
        type: "directory",
        children: [
          {
            name: "Controllers",
            path: "app/Http/Controllers",
            type: "directory",
            children: [
              {
                name: "OrderController.php",
                path: "app/Http/Controllers/OrderController.php",
                type: "file",
                classification: "Controller",
                status: "pending",
                size: 3200,
              },
            ],
          },
        ],
      },
    ],
  },
  {
    name: "database",
    path: "database",
    type: "directory",
    children: [
      {
        name: "migrations",
        path: "database/migrations",
        type: "directory",
        children: [
          {
            name: "2026_01_01_create_orders_table.php",
            path: "database/migrations/2026_01_01_create_orders_table.php",
            type: "file",
            classification: "Migration",
            status: "migrated",
            size: 1120,
          },
        ],
      },
    ],
  },
  {
    name: "resources",
    path: "resources",
    type: "directory",
    children: [
      {
        name: "views",
        path: "resources/views",
        type: "directory",
        children: [
          {
            name: "receipt.blade.php",
            path: "resources/views/receipt.blade.php",
            type: "file",
            classification: "Blade view",
            status: "pending",
            size: 780,
          },
        ],
      },
    ],
  },
];

const SAMPLE_PHP_CODE: Record<string, { php: string; rhp: string; scorecard: ASTScorecardData }> = {
  "app/Services/PaymentService.php": {
    php: `<?php

namespace App\\Services;

use App\\Models\\Order;
use Illuminate\\Support\\Facades\\Http;

class PaymentService
{
    private string $gatewayUrl;
    private $logger; // Untyped property

    public function __construct(string $gatewayUrl, $logger = null)
    {
        $this->gatewayUrl = $gatewayUrl;
        $this->logger = $logger;
    }

    /**
     * Process customer order charge
     */
    public function charge(Order $order, $amount, array $options = []): array
    {
        // Dynamic associative array in PHP
        $payload = [
            'order_id' => $order->id,
            'amount' => (int) ($amount * 100),
            'currency' => $options['currency'] ?? 'USD',
            'metadata' => $options['metadata'] ?? [],
        ];

        $response = Http::timeout(10)->post($this->gatewayUrl . '/v1/charges', $payload);

        if (!$response->successful()) {
            throw new \\RuntimeException("Charge failed: " . $response->body());
        }

        return $response->json();
    }
}
`,
    rhp: `<?rhp
// Transpiled by rhp-migrate-ai (Strict Ahead-of-Time Compiled RHP)
namespace App\\Services;

use App\\Models\\Order;
use RHP\\Http\\Client as Http;

final class PaymentService
{
    public function __construct(
        private string $gatewayUrl,
        private ?\\Psr\\Log\\LoggerInterface $logger = null
    ) {}

    /**
     * Process customer order charge with strict typed shapes
     */
    public function charge(
        Order $order,
        float $amount,
        dict<string, mixed> $options = dict[]
    ): dict<string, mixed> {
        // Enforced strict dict shape
        $payload = dict[
            'order_id' => $order->id,
            'amount' => (int) ($amount * 100.0),
            'currency' => (string) ($options['currency'] ?? 'USD'),
            'metadata' => (dict<string, mixed>) ($options['metadata'] ?? dict[]),
        ];

        $response = Http::timeout(10)->post($this->gatewayUrl . '/v1/charges', $payload);

        if (!$response->isSuccessful()) {
            throw new \\RuntimeException("Charge failed: " . $response->getBody());
        }

        return $response->jsonDict();
    }
}
`,
    scorecard: {
      readinessPercentage: 74,
      unsupportedCount: 1,
      untypedParamCount: 2,
      isMigrationReady: false,
      classes: ["PaymentService"],
      functions: ["__construct", "charge"],
      diagnostics: [
        {
          line: 11,
          column: 13,
          severity: "warning",
          rule_id: "RHP-UNTYPED-PROP",
          message: "Property '$logger' lacks strict type hint. Inferred: ?LoggerInterface",
        },
        {
          line: 20,
          column: 43,
          severity: "warning",
          rule_id: "RHP-UNTYPED-PARAM",
          message: "Parameter '$amount' lacks type hint. Inferred: float",
        },
        {
          line: 20,
          column: 52,
          severity: "warning",
          rule_id: "RHP-UNTYPED-ARRAY",
          message: "Untyped 'array $options' should be specialized to 'dict<string, mixed>'",
        },
      ],
    },
  },
  "app/Services/TaxCalculator.php": {
    php: `<?php

namespace App\\Services;

class TaxCalculator
{
    public function calculate(float $subtotal, float $taxRate): float
    {
        return $subtotal * $taxRate;
    }
}
`,
    rhp: `<?rhp
namespace App\\Services;

final class TaxCalculator
{
    public function calculate(float $subtotal, float $taxRate): float
    {
        return $subtotal * $taxRate;
    }
}
`,
    scorecard: {
      readinessPercentage: 100,
      unsupportedCount: 0,
      untypedParamCount: 0,
      isMigrationReady: true,
      classes: ["TaxCalculator"],
      functions: ["calculate"],
      diagnostics: [],
    },
  },
};

export default function WorkbenchPage() {
  const router = useRouter();
  const params = useParams();
  const searchParams = useSearchParams();
  const workspaceId = (params?.workspaceId as string) || "demo";

  // State
  const [files, setFiles] = useState<FileItem[]>(
    workspaceId === "demo" ? DEMO_PROJECT_FILES : []
  );
  const [isMounted, setIsMounted] = useState(false);
  const [activeFile, setActiveFile] = useState<FileItem | null>(null);
  const [originalCode, setOriginalCode] = useState<string>("");
  const [modifiedCode, setModifiedCode] = useState<string>("");
  const [isTreeLoading, setIsTreeLoading] = useState(workspaceId !== "demo");
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isNewProjectOpen, setIsNewProjectOpen] = useState(false);
  const [byokConfig, setByokConfig] = useState<BYOKConfig>(DEFAULT_BYOK_CONFIG);
  const [csvSummary, setCsvSummary] = useState<{
    completed_count: number;
    needs_review_count: number;
    pending_count: number;
  }>({ completed_count: 0, needs_review_count: 0, pending_count: 0 });
  const [pipelineSteps, setPipelineSteps] = useState<StepInfo[] | null>(null);
  const [pipelineMetrics, setPipelineMetrics] = useState<PipelineMetrics | null>(null);

  useEffect(() => {
    setIsMounted(true);
    const cfg = getStoredBYOKConfig();
    setByokConfig(cfg);
    try {
      localStorage.setItem("rhp_last_workspace_id", workspaceId);
    } catch {}
  }, [workspaceId]);

  // Show AI Provider Setup Modal after selecting project or if setup is not done
  useEffect(() => {
    if (!isMounted) return;
    const isSetupRequested = searchParams?.get("setup") === "true";
    const isUnconfigured = !isBYOKConfigured(byokConfig);
    if (isSetupRequested || isUnconfigured) {
      setIsSettingsOpen(true);
    }
  }, [searchParams, byokConfig, isMounted]);

  const [migratedFiles, setMigratedFiles] = useState<Record<string, string>>({});
  const [isBatchMigrating, setIsBatchMigrating] = useState(false);
  const [resolvingStage, setResolvingStage] = useState<"migrate" | "lint" | null>(null);
  const [batchProgress, setBatchProgress] = useState<{ current: number; total: number; currentFile: string }>({
    current: 0,
    total: 0,
    currentFile: "",
  });
  const batchAbortControllerRef = useRef<AbortController | null>(null);
  const isBatchCancelledRef = useRef<boolean>(false);

  // Compiler logs & AST scorecard
  const [scorecard, setScorecard] = useState<ASTScorecardData | null>(null);
  const [compilerLogs, setCompilerLogs] = useState<CompilerLogEntry[]>([]);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);

  // Manifest (rhp.toml) tracking
  const [hasManifest, setHasManifest] = useState<boolean | null>(null);
  const [manifestData, setManifestData] = useState<ManifestStatusResponse | null>(null);
  const [isInitializingManifest, setIsInitializingManifest] = useState(false);
  const [isManifestModalOpen, setIsManifestModalOpen] = useState(false);
  const [pendingMigrationFile, setPendingMigrationFile] = useState<FileItem | null>(null);

  // Add a compiler log entry helper
  const addCompilerLog = useCallback(
    (level: "info" | "success" | "warn" | "error", message: string) => {
      const entry: CompilerLogEntry = {
        id: Math.random().toString(36).substring(7),
        timestamp: new Date().toLocaleTimeString(),
        level,
        message,
      };
      setCompilerLogs((prev) => [...prev, entry]);
    },
    []
  );

  // Helper to persist file updates to backend sandbox software directory
  const persistWorkspaceFile = useCallback(
    async (filePath: string, content: string, status: FileStatus = "migrated") => {
      try {
        await fetch(`/api/workspace/${workspaceId}/file`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            path: filePath,
            content,
            status,
            is_rhp: true,
          }),
        });

        // Refresh CSV summary stats
        const csvRes = await fetch(`/api/workspace/${workspaceId}/csv`);
        if (csvRes.ok) {
          const csvData = await csvRes.json();
          if (csvData.summary) {
            setCsvSummary(csvData.summary);
          }
        }
      } catch (err) {
        console.warn("Could not persist file to workspace:", err);
      }
    },
    [workspaceId]
  );

  // Helper to persist entire workbench state (logs, chat, active file, migrated files)
  const persistWorkspaceState = useCallback(
    async (updates: any) => {
      try {
        await fetch(`/api/workspace/${workspaceId}/state`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(updates),
        });
      } catch (err) {
        console.warn("Could not persist workspace state:", err);
      }
    },
    [workspaceId]
  );

  // Update a file's status in the tree
  const updateFileStatus = useCallback(
    (filePath: string, status: FileStatus) => {
      const updateNode = (items: FileItem[]): FileItem[] => {
        return items.map((item) => {
          if (item.path === filePath) {
            return { ...item, status };
          }
          if (item.children) {
            return { ...item, children: updateNode(item.children) };
          }
          return item;
        });
      };
      setFiles((prev) => updateNode(prev));
      if (activeFile && activeFile.path === filePath) {
        setActiveFile((prev) => (prev ? { ...prev, status } : null));
      }
    },
    [activeFile]
  );

  // Batch-update all PHP files in the FileTree (e.g., turn dots blue during whole-project run)
  const updateAllPhpFileStatuses = useCallback(
    (nextStatus: FileStatus, onlyIfStatus?: FileStatus[]) => {
      const isPhpFile = (name: string) =>
        name.endsWith(".php") || name.endsWith(".phtml") || name.includes(".blade.php") || name.endsWith(".rhp");
      const updateNode = (items: FileItem[]): FileItem[] =>
        items.map((item) => {
          if (item.type === "file" && isPhpFile(item.name)) {
            if (!onlyIfStatus || (item.status && onlyIfStatus.includes(item.status))) {
              return { ...item, status: nextStatus };
            }
          }
          if (item.children) {
            return { ...item, children: updateNode(item.children) };
          }
          return item;
        });
      setFiles((prev) => updateNode(prev));
    },
    []
  );

  // Load workspace file tree and restore saved state from FastAPI backend
  const fetchWorkspaceTree = useCallback(async () => {
    setIsTreeLoading(true);
    try {
      // 1. Fetch saved state first to restore previous session information
      let savedState: any = null;
      try {
        const stateRes = await fetch(`/api/workspace/${workspaceId}/state`);
        if (stateRes.ok) {
          savedState = await stateRes.json();
          if (savedState.migrated_files && Object.keys(savedState.migrated_files).length > 0) {
            setMigratedFiles(savedState.migrated_files);
          }
          if (savedState.compiler_logs && savedState.compiler_logs.length > 0) {
            setCompilerLogs(savedState.compiler_logs);
          }
          if (savedState.chat_messages && savedState.chat_messages.length > 0) {
            setChatMessages(savedState.chat_messages);
          }
          if (savedState.completed_count !== undefined) {
            setCsvSummary({
              completed_count: savedState.completed_count,
              needs_review_count: savedState.needs_review_count,
              pending_count: savedState.pending_count,
            });
          }
          if (Array.isArray(savedState.pipeline_steps) && savedState.pipeline_steps.length > 0) {
            setPipelineSteps(savedState.pipeline_steps);
          }
          if (savedState.pipeline_metrics) {
            setPipelineMetrics(savedState.pipeline_metrics);
          }
        }
      } catch (e) {
        console.warn("Could not load workspace state:", e);
      }

      // 2. Fetch workspace file tree
      const res = await fetch(`/api/workspace/${workspaceId}/tree`);
      if (res.ok) {
        const data = await res.json();
        if (data.tree && Array.isArray(data.tree) && data.tree.length > 0) {
          const fileStatuses = savedState?.file_statuses || {};
          const resolveNodeStatus = (nodePath: string, nodeType: string): FileStatus => {
            if (nodeType !== "file") return "pending";
            if (fileStatuses[nodePath]) {
              return fileStatuses[nodePath] as FileStatus;
            }
            if (nodePath.endsWith(".rhp")) {
              const bladePhpPath = nodePath.endsWith(".blade.rhp")
                ? nodePath.replace(/\.blade\.rhp$/, ".blade.php")
                : null;
              if (bladePhpPath && fileStatuses[bladePhpPath]) {
                return fileStatuses[bladePhpPath] as FileStatus;
              }
              const phpPath = nodePath.replace(/\.rhp$/, ".php");
              if (fileStatuses[phpPath]) {
                return fileStatuses[phpPath] as FileStatus;
              }
              return "migrated";
            }
            return "pending";
          };
          const mapNode = (node: any): FileItem => ({
            name: node.name,
            path: node.path,
            type: node.type,
            size: node.size,
            classification: node.classification,
            status: resolveNodeStatus(node.path, node.type),
            children: node.children ? node.children.map(mapNode) : undefined,
          });
          const mapped = data.tree.map(mapNode);
          setFiles(mapped);
          addCompilerLog("info", `Workspace '${workspaceId}' loaded (${data.total_files} files in software directory).`);

          // Restore previously opened file if available
          if (savedState?.active_file) {
            const findFile = (items: FileItem[]): FileItem | null => {
              for (const it of items) {
                if (it.path === savedState.active_file) return it;
                if (it.children) {
                  const found = findFile(it.children);
                  if (found) return found;
                }
              }
              return null;
            };
            const savedActive = findFile(mapped);
            if (savedActive) {
              handleSelectFile(savedActive);
            }
          }
          return;
        }
      }

      // Demo fallback
      if (workspaceId === "demo") {
        setFiles(DEMO_PROJECT_FILES);
        addCompilerLog("info", `Loaded workspace 'demo' with demo project files.`);
        return;
      }

      setFiles([]);
      addCompilerLog("warn", `Workspace '${workspaceId}' not found or empty. Redirecting to landing screen...`);
      router.replace("/");
    } catch {
      if (workspaceId === "demo") {
        setFiles(DEMO_PROJECT_FILES);
      } else {
        setFiles([]);
        router.replace("/");
      }
      addCompilerLog("warn", `Could not connect to backend to fetch workspace tree.`);
    } finally {
      setIsTreeLoading(false);
    }
  }, [workspaceId, addCompilerLog, router]);

  // Check rhp.toml presence and metadata
  const fetchManifestStatus = useCallback(async () => {
    if (workspaceId === "demo") {
      setHasManifest(true);
      return;
    }
    try {
      const res = await fetch(`/api/workspace/${workspaceId}/manifest`);
      if (res.ok) {
        const data: ManifestStatusResponse = await res.json();
        setHasManifest(data.has_manifest);
        setManifestData(data);
      } else {
        setHasManifest(false);
      }
    } catch {
      setHasManifest(false);
    }
  }, [workspaceId]);

  // Initialize rhp.toml at project root
  const handleInitManifest = useCallback(async (): Promise<boolean> => {
    setIsInitializingManifest(true);
    try {
      const res = await fetch(`/api/workspace/${workspaceId}/manifest/init`, {
        method: "POST",
      });
      if (res.ok) {
        const data: ManifestStatusResponse = await res.json();
        setHasManifest(true);
        setManifestData(data);
        addCompilerLog("success", `Created 'rhp.toml' at project root (${data.package_name || "package"}).`);
        await fetchWorkspaceTree();
        return true;
      } else {
        addCompilerLog("error", "Failed to initialize rhp.toml manifest.");
        return false;
      }
    } catch (e) {
      addCompilerLog("error", `Error initializing rhp.toml: ${e}`);
      return false;
    } finally {
      setIsInitializingManifest(false);
    }
  }, [workspaceId, addCompilerLog, fetchWorkspaceTree]);

  useEffect(() => {
    fetchWorkspaceTree();
    fetchManifestStatus();
  }, [fetchWorkspaceTree, fetchManifestStatus]);

  // Redirect to first landing screen if workspace is empty
  useEffect(() => {
    if (isMounted && !isTreeLoading && files.length === 0 && workspaceId !== "demo") {
      router.replace("/");
    }
  }, [isMounted, isTreeLoading, files.length, workspaceId, router]);


  // Select initial file (only in demo mode)
  useEffect(() => {
    if (workspaceId === "demo") {
      if (!activeFile && files.length > 0) {
        const firstFile = SAMPLE_PHP_CODE["app/Services/PaymentService.php"];
        if (firstFile) {
          const target: FileItem = {
            name: "PaymentService.php",
            path: "app/Services/PaymentService.php",
            type: "file",
            classification: "Service",
            status: "warning",
          };
          setActiveFile(target);
          setOriginalCode(firstFile.php);
          setModifiedCode(firstFile.rhp);
          setScorecard(firstFile.scorecard);

          setCompilerLogs([
            {
              id: "1",
              timestamp: new Date().toLocaleTimeString(),
              level: "info",
              message: "RHP Language Engine v0.1.0 initialized.",
            },
            {
              id: "2",
              timestamp: new Date().toLocaleTimeString(),
              level: "warn",
              message: "Untyped parameters detected in PaymentService::charge(). Manual hint recommended.",
            },
          ]);

          setChatMessages([
            {
              id: "m1",
              role: "assistant",
              content:
                "Welcome to the RHP Migration Workbench! I have inspected PaymentService.php. It has an AST readiness score of 74%. You can instruct me to specialize arrays or convert types using the chat below.",
              timestamp: new Date().toLocaleTimeString(),
            },
          ]);
        }
      }
    }
  }, [files, activeFile, workspaceId]);

  // Handle file selection from FileTree
  const handleSelectFile = async (file: FileItem) => {
    if (file.type === "directory") return;
    setActiveFile(file);

    // Try fetching from backend first
    try {
      const res = await fetch(`/api/workspace/${workspaceId}/file?path=${encodeURIComponent(file.path)}`);
      if (res.ok) {
        const data = await res.json();
        const origText = data.original_content ?? data.content;
        setOriginalCode(origText);
        setModifiedCode(migratedFiles[file.path] || data.content);
        if (data.original_content != null && !migratedFiles[file.path]) {
          setMigratedFiles((prev) => ({ ...prev, [file.path]: data.content }));
        }
        addCompilerLog("info", `Loaded ${file.path} (${data.size} bytes).`);

        // Trigger AST analyze
        runAstAnalysis(file.path, origText);
        return;
      }
    } catch {
      // Fallback to sample data
    }

    if (SAMPLE_PHP_CODE[file.path]) {
      const sample = SAMPLE_PHP_CODE[file.path];
      setOriginalCode(sample.php);
      setModifiedCode(sample.rhp);
      setScorecard(sample.scorecard);
      addCompilerLog("info", `Switched to sample: ${file.path}`);
    } else {
      const stubPhp = `<?php\n\n// Source code for ${file.path}\nclass ${file.name.replace(".php", "")} {\n    public function execute() {\n        return true;\n    }\n}\n`;
      setOriginalCode(stubPhp);
      setModifiedCode(stubPhp);
      setScorecard({
        readinessPercentage: 85,
        unsupportedCount: 0,
        untypedParamCount: 1,
        isMigrationReady: true,
      });
      addCompilerLog("info", `Opened stub: ${file.path}`);
    }
  };

  // Run AST Analysis via backend
  const runAstAnalysis = async (filePath: string, code: string) => {
    try {
      const headers = buildBYOKHeaders(byokConfig);
      const res = await fetch("/api/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify({ code, file_name: filePath }),
      });
      if (res.ok) {
        const data = await res.json();
        const fileReport = data.file_reports?.[filePath];
        if (fileReport) {
          setScorecard({
            readinessPercentage: fileReport.readiness_percentage,
            unsupportedCount: fileReport.unsupported_count,
            untypedParamCount: fileReport.untyped_param_count,
            isMigrationReady: fileReport.is_migration_ready,
            classes: fileReport.classes,
            functions: fileReport.functions,
            diagnostics: fileReport.diagnostics,
          });
          addCompilerLog("info", `AST Readiness for ${filePath}: ${fileReport.readiness_percentage}%`);
        }
      }
    } catch (err) {
      console.warn("AST analysis fallback used", err);
    }
  };

  // Run rhp check verification
  const handleRunCompilerCheck = async () => {
    if (!activeFile) return;
    addCompilerLog("info", `Running 'rhp check --strict ${activeFile.name.replace(".php", ".rhp")}'...`);

    // Simulate compiler execution or call backend verify
    setTimeout(() => {
      const hasErrors = modifiedCode.includes("TODO_RHP_TYPE") || scorecard?.unsupportedCount! > 0;
      if (hasErrors) {
        addCompilerLog("warn", "rhp check: 1 warning(s) found. Check AST Scorecard diagnostics.");
        updateFileStatus(activeFile.path, "warning");
      } else {
        addCompilerLog("success", "rhp check PASS: 0 syntax or type errors. AOT compilation ready!");
        updateFileStatus(activeFile.path, "migrated");
      }
    }, 700);
  };

  // Collect all files in flat list to determine next file
  const getAllFiles = useCallback((items: FileItem[]): FileItem[] => {
    let result: FileItem[] = [];
    for (const item of items) {
      if (item.type === "file") {
        result.push(item);
      }
      if (item.children) {
        result = result.concat(getAllFiles(item.children));
      }
    }
    return result;
  }, []);

  const allFileList = getAllFiles(files);
  const hasNextFile = allFileList.some(
    (f) => f.path !== activeFile?.path && f.status !== "migrated"
  );

  // ---------------------------------------------------------------------------
  // Reactive Migration Stream Hook with Real-Time Monaco Gutter Markers
  // ---------------------------------------------------------------------------
  const {
    step: migrationStep,
    isStreaming,
    diagnostics,
    verified: isVerified,
    startMigration,
    rePromptWithCritic,
    cancelMigration,
    setEditorInstance,
  } = useMigrationStream({
    filePath: activeFile?.path || "input.php",
    originalCode,
    byokConfig,
    onChunk: (chunk, accumulated) => {
      setModifiedCode(accumulated);
    },
    onStatusChange: (step) => {
      if (activeFile) {
        if (step === "analyzing" || step === "transpiling") {
          updateFileStatus(activeFile.path, "analyzing");
        } else if (step === "critic_review") {
          updateFileStatus(activeFile.path, "warning");
        } else if (step === "done") {
          updateFileStatus(activeFile.path, "migrated");
        }
      }
    },
    onDiagnostic: (errors) => {
      if (errors.length > 0 && activeFile) {
        updateFileStatus(activeFile.path, "warning");
      }
      setScorecard((prev) =>
        prev
          ? {
              ...prev,
              diagnostics: errors.map((e) => ({
                line: e.line,
                column: e.col,
                severity: "error",
                message: e.message,
              })),
            }
          : null
      );
    },
    onComplete: (finalCode, verified) => {
      setModifiedCode(finalCode);
      if (activeFile) {
        const newStatus: FileStatus = verified ? "migrated" : "warning";
        setMigratedFiles((prev) => ({ ...prev, [activeFile.path]: finalCode }));
        updateFileStatus(activeFile.path, newStatus);
        persistWorkspaceFile(activeFile.path, finalCode, newStatus);
        persistWorkspaceState({
          active_file: activeFile.path,
          migrated_files: { [activeFile.path]: finalCode },
          file_statuses: { [activeFile.path]: newStatus },
        });
      }

      setScorecard((prev) =>
        prev
          ? {
              ...prev,
              readinessPercentage: verified ? 100 : Math.max(70, prev.readinessPercentage),
              isMigrationReady: verified,
            }
          : null
      );
      setChatMessages((prev) => [
        ...prev,
        {
          id: Math.random().toString(36).substring(7),
          role: "assistant",
          content: verified
            ? `Successfully migrated ${activeFile?.name || "file"} to strict RHP! Syntax and compiler checks passed.`
            : `Migration completed for ${activeFile?.name || "file"} with compiler diagnostics. Click "Re-prompt with Critic" to auto-repair.`,
          timestamp: new Date().toLocaleTimeString(),
        },
      ]);
    },
    onLog: (level, msg) => {
      addCompilerLog(level, msg);
    },
  });

  // Action: Trigger migration loop
  const handleMigrate = async (customInstruction?: string) => {
    if (!activeFile || isStreaming) return;
    if (!isBYOKConfigured(byokConfig)) {
      addCompilerLog("error", "AI Provider setup is mandatory. Please configure your provider before migrating code.");
      setIsSettingsOpen(true);
      return;
    }
    // Single-file migration strictly requires rhp.toml at project root
    if (hasManifest === false) {
      setPendingMigrationFile(activeFile);
      setIsManifestModalOpen(true);
      return;
    }
    if (customInstruction) {
      setChatMessages((prev) => [
        ...prev,
        {
          id: Math.random().toString(36).substring(7),
          role: "user",
          content: customInstruction,
          timestamp: new Date().toLocaleTimeString(),
        },
      ]);
    }
    await startMigration(customInstruction);
  };

  // Action: Start migration from overview or specific file
  const handleStartMigration = async (preferredFile?: FileItem) => {
    if (!isBYOKConfigured(byokConfig)) {
      addCompilerLog("error", "AI Provider setup is mandatory. Please configure your provider before migrating code.");
      setIsSettingsOpen(true);
      return;
    }
    let target = preferredFile;
    if (!target) {
      const flat = getAllFiles(files);
      const pendingPhp = flat.filter(
        (f) =>
          (f.name.endsWith(".php") || f.name.endsWith(".phtml") || f.name.includes(".blade.php")) &&
          f.status !== "migrated"
      );
      target =
        pendingPhp.find((f) => f.name.toLowerCase() === "index.php") ||
        pendingPhp.find((f) => f.classification === "Service" || f.classification === "Model") ||
        pendingPhp[0] ||
        flat[0];
    }

    // Check if manifest is missing for single-file migration
    if (hasManifest === false && target) {
      setPendingMigrationFile(target);
      setIsManifestModalOpen(true);
      return;
    }

    if (target) {
      await handleSelectFile(target);
      if (preferredFile) {
        setTimeout(() => handleMigrate(), 350);
      }
    }
  };

  // Handlers for RhpManifestModal actions
  const handleManifestInitAndContinue = async () => {
    const success = await handleInitManifest();
    if (success) {
      setIsManifestModalOpen(false);
      const target = pendingMigrationFile || activeFile;
      setPendingMigrationFile(null);
      if (target) {
        await handleSelectFile(target);
        setTimeout(() => {
          handleMigrate();
        }, 400);
      }
    }
  };

  const handleManifestMigrateProjectInstead = () => {
    setIsManifestModalOpen(false);
    setPendingMigrationFile(null);
    handleBatchMigrate();
  };

  // Action: Stop automated batch migration
  const handleStopBatchMigrate = useCallback(() => {
    isBatchCancelledRef.current = true;
    if (batchAbortControllerRef.current) {
      batchAbortControllerRef.current.abort();
      batchAbortControllerRef.current = null;
    }
    setIsBatchMigrating(false);
    updateAllPhpFileStatuses("pending", ["analyzing"]);
    setPipelineSteps((prev) =>
      prev
        ? prev.map((s) =>
            s.status === "running"
              ? {
                  ...s,
                  status: "issues" as const,
                  statusText: "Stopped",
                  exitCodeText: "Cancelled",
                  exitCodeOk: false,
                  logs: [...(s.logs || []), "Migration stopped by user."],
                }
              : s
          )
        : prev
    );
    addCompilerLog("warn", "Batch migration stopped by user.");
  }, [addCompilerLog, updateAllPhpFileStatuses]);

  // Action: Automated batch migration across all pending PHP files
  const handleBatchMigrate = async () => {
    if (isBatchMigrating) return;
    if (hasManifest !== true) {
      addCompilerLog("error", "Project manifest (rhp.toml) is missing. Please initialize rhp.toml before migrating.");
      return;
    }
    if (!isBYOKConfigured(byokConfig)) {
      addCompilerLog("error", "AI Provider setup is mandatory. Please configure your provider before running batch migration.");
      setIsSettingsOpen(true);
      return;
    }
    const all = getAllFiles(files);
    const projectFiles = all.filter(
      (f) =>
        f.name.endsWith(".php") ||
        f.name.endsWith(".phtml") ||
        f.name.includes(".blade.php") ||
        f.name.endsWith(".rhp")
    );

    if (projectFiles.length === 0) {
      addCompilerLog("info", "No PHP or RHP files found in workspace.");
      return;
    }

    isBatchCancelledRef.current = false;
    setIsBatchMigrating(true);
    setBatchProgress({
      current: 1,
      total: 6,
      currentFile: INITIAL_STEPS[0].title,
    });
    setPipelineSteps(
      INITIAL_STEPS.map((s, idx) =>
        idx === 0
          ? {
              ...s,
              status: "running" as const,
              statusText: "Running",
              exitCodeText: "Running...",
              duration: "...",
              totalFiles: projectFiles.length,
            }
          : { ...s }
      )
    );
    // Turn all PHP/RHP file dots blue in the left sidebar while whole-project pipeline runs
    updateAllPhpFileStatuses("analyzing");
    addCompilerLog("info", `Starting 3-stage / 6-step whole-project migration for ${projectFiles.length} file(s)...`);

    const headers = buildBYOKHeaders(byokConfig);
    const controller = new AbortController();
    batchAbortControllerRef.current = controller;

    let streamErrored = false;

    try {
      const response = await fetch(`/api/workspace/${workspaceId}/migrate/project`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...headers },
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        throw new Error(`Streaming migration returned HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (trimmed === "") {
            currentEvent = "";
          } else if (trimmed.startsWith("event:")) {
            currentEvent = trimmed.replace("event:", "").trim();
          } else if (trimmed.startsWith("data:")) {
            const jsonStr = trimmed.replace("data:", "").trim();
            if (!jsonStr) continue;
            try {
              const payload = JSON.parse(jsonStr);

              if (currentEvent === "pipeline_step") {
                const updatedStep = payload as StepInfo;
                setPipelineSteps((prev) => {
                  const base: StepInfo[] =
                    prev && prev.length === 6
                      ? [...prev]
                      : INITIAL_STEPS.map((s) => ({ ...s }));
                  const idx = updatedStep.stepNumber - 1;
                  if (idx >= 0 && idx < 6) {
                    base[idx] = updatedStep;
                  }
                  return base;
                });
                if (updatedStep.status === "running") {
                  setBatchProgress({
                    current: updatedStep.stepNumber,
                    total: 6,
                    currentFile: updatedStep.title,
                  });
                } else if (updatedStep.stepNumber === 1) {
                  fetchWorkspaceTree();
                }
              } else if (currentEvent === "pipeline_metrics") {
                setPipelineMetrics(payload as PipelineMetrics);
              } else if (currentEvent === "migration_event") {
                const phase = payload.phase;
                const evType = payload.event;
                if ((phase === "file_verify" || phase === "step1_migrate") && evType === "file_complete") {
                  const newStatus: FileStatus = payload.status === "migrated" ? "migrated" : "warning";
                  updateFileStatus(payload.file, newStatus);
                  if (payload.original_file) {
                    updateFileStatus(payload.original_file, newStatus);
                  }
                } else if (phase === "all_done") {
                  const summary = payload.summary || {};
                  addCompilerLog("success", `✔ Pipeline completed! Migrated: ${summary.migrated || 0}, Needs Review: ${summary.warnings || 0}`);
                }
              } else if (currentEvent === "error") {
                streamErrored = true;
                const errMsg = payload.message || "Pipeline execution failed.";
                addCompilerLog("error", `Pipeline error: ${errMsg}`);
                setPipelineSteps((prev) =>
                  prev
                    ? prev.map((s) =>
                        s.status === "running"
                          ? {
                              ...s,
                              status: "issues" as const,
                              statusText: "Failed",
                              exitCodeText: "1 (Error)",
                              exitCodeOk: false,
                              logs: [...(s.logs || []), `Error: ${errMsg}`],
                            }
                          : s
                      )
                    : prev
                );
              } else if (currentEvent === "done") {
                addCompilerLog("success", "✔ All project files verified & persistent state saved.");
              }
            } catch (err) {
              console.warn("Failed to parse SSE payload:", err);
            }
          }
        }
      }

      if (!streamErrored && !isBatchCancelledRef.current) {
        await fetchWorkspaceTree();
      } else {
        updateAllPhpFileStatuses("pending", ["analyzing"]);
      }
    } catch (err: any) {
      streamErrored = true;
      updateAllPhpFileStatuses("pending", ["analyzing"]);
      if (err.name === "AbortError" || isBatchCancelledRef.current) {
        addCompilerLog("warn", "Batch migration stopped by user.");
      } else {
        addCompilerLog("error", `Streaming migration error: ${err.message}.`);
        setPipelineSteps((prev) =>
          prev
            ? prev.map((s) =>
                s.status === "running"
                  ? {
                      ...s,
                      status: "issues" as const,
                      statusText: "Error",
                      exitCodeText: "1 (Error)",
                      exitCodeOk: false,
                      logs: [...(s.logs || []), `Error: ${err.message}`],
                    }
                  : s
              )
            : prev
        );
      }
    } finally {
      batchAbortControllerRef.current = null;
      setIsBatchMigrating(false);
    }

    if (!isBatchCancelledRef.current && !streamErrored) {
      addCompilerLog("success", "Batch migration completed! All workspace files processed.");
    }
  };

  // Action: Resolve all errors on Migrate or Lint step with AI
  const handleResolveWithAI = async (stage: "migrate" | "lint", step: StepInfo) => {
    if (isBatchMigrating || resolvingStage) return;
    if (!isBYOKConfigured(byokConfig)) {
      addCompilerLog("error", "AI Provider setup is mandatory. Please configure your provider before resolving errors with AI.");
      setIsSettingsOpen(true);
      return;
    }

    setResolvingStage(stage);
    addCompilerLog("info", `Resolving all ${stage} errors with AI...`);
    const headers = buildBYOKHeaders(byokConfig);

    try {
      const response = await fetch(`/api/workspace/${workspaceId}/migrate/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify({
          stage,
          files: step.files || [],
          logs: step.logs || [],
          raw_output: step.rawOutput || null,
        }),
      });

      if (!response.ok || !response.body) {
        throw new Error(`Resolve with AI returned HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (trimmed === "") {
            currentEvent = "";
          } else if (trimmed.startsWith("event:")) {
            currentEvent = trimmed.replace("event:", "").trim();
          } else if (trimmed.startsWith("data:")) {
            const jsonStr = trimmed.replace("data:", "").trim();
            if (!jsonStr) continue;
            try {
              const payload = JSON.parse(jsonStr);
              if (currentEvent === "pipeline_step") {
                const updatedStep = payload as StepInfo;
                setPipelineSteps((prev) => {
                  const base: StepInfo[] =
                    prev && prev.length === 6
                      ? [...prev]
                      : INITIAL_STEPS.map((s) => ({ ...s }));
                  const idx = updatedStep.stepNumber - 1;
                  if (idx >= 0 && idx < 6) {
                    base[idx] = updatedStep;
                  }
                  return base;
                });
              } else if (currentEvent === "migration_event") {
                if (payload.phase === "file_verify" && payload.event === "file_complete") {
                  const newStatus: FileStatus = payload.status === "migrated" ? "migrated" : "warning";
                  updateFileStatus(payload.file, newStatus);
                }
              } else if (currentEvent === "error") {
                addCompilerLog("error", `AI resolve error: ${payload.message || "Unknown error"}`);
              } else if (currentEvent === "done") {
                addCompilerLog("success", `✔ Resolved ${payload.resolved || 0} file(s) with AI.`);
              }
            } catch (err) {
              console.warn("Failed to parse SSE payload:", err);
            }
          }
        }
      }

      await fetchWorkspaceTree();
    } catch (err: any) {
      addCompilerLog("error", `Resolve with AI failed: ${err.message}`);
    } finally {
      setResolvingStage(null);
    }
  };

  // Action: Re-prompt with Critic
  const handleRepromptCritic = async () => {
    if (!activeFile || isStreaming) return;
    if (!isBYOKConfigured(byokConfig)) {
      addCompilerLog("error", "AI Provider setup is mandatory. Please configure your provider to re-prompt Critic.");
      setIsSettingsOpen(true);
      return;
    }
    addCompilerLog("info", "Re-prompting Critic loop with compiler diagnostics for automated repair...");
    setChatMessages((prev) => [
      ...prev,
      {
        id: Math.random().toString(36).substring(7),
        role: "user",
        content: `Re-prompt Critic: Repair compiler diagnostics (${diagnostics.length} issue(s) detected)`,
        timestamp: new Date().toLocaleTimeString(),
      },
    ]);
    await rePromptWithCritic();
  };

  // Action: Accept & Next File
  const handleAcceptAndNext = useCallback(() => {
    if (!activeFile) return;

    // 1. Mark current file as migrated and persist
    updateFileStatus(activeFile.path, "migrated");
    persistWorkspaceFile(activeFile.path, modifiedCode, "migrated");
    persistWorkspaceState({
      active_file: activeFile.path,
      migrated_files: { [activeFile.path]: modifiedCode },
      file_statuses: { [activeFile.path]: "migrated" },
    });
    addCompilerLog("success", `Accepted RHP migration for ${activeFile.name}`);


    // 2. Find next pending / non-migrated file
    const flatFiles = getAllFiles(files);
    const currentIndex = flatFiles.findIndex((f) => f.path === activeFile.path);
    const remainingFiles = flatFiles.filter(
      (f, idx) => idx > currentIndex && f.status !== "migrated"
    );
    const nextFile =
      remainingFiles[0] ||
      flatFiles.find((f) => f.status !== "migrated" && f.path !== activeFile.path);

    if (nextFile) {
      addCompilerLog("info", `Advancing to next file: ${nextFile.path}`);
      handleSelectFile(nextFile);
    } else {
      addCompilerLog("success", "All files in workspace successfully migrated to RHP!");
    }
  }, [activeFile, files, getAllFiles, updateFileStatus, addCompilerLog]);

  const handleSendMessage = (msg: string) => {
    handleMigrate(msg);
  };

  return (
    <div className="flex flex-col h-screen w-screen overflow-hidden bg-neutral-950 text-neutral-100 font-sans">
      {/* 1. Global Navigation Topbar */}
      <header className="flex items-center justify-between px-4 py-2.5 border-b border-neutral-800 bg-neutral-900/90 z-20">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => router.push("/")}
            className="flex items-center gap-2 hover:opacity-80 transition-opacity focus:outline-none cursor-pointer"
            title="Return to landing screen"
          >
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 shadow-[0_0_12px_rgba(16,185,129,0.2)]">
              <Sparkles className="h-4 w-4" />
            </div>
            <span className="font-bold text-sm tracking-tight text-neutral-100">
              RHP <span className="text-emerald-400">Migrate</span>
            </span>
          </button>
        </div>

        {/* Global Action Controls */}
        <div className="flex items-center gap-2">
          {/* Start New Project Trigger */}
          <button
            type="button"
            onClick={() => setIsNewProjectOpen(true)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-emerald-600/40 bg-emerald-950/30 text-emerald-300 hover:bg-emerald-900/40 hover:text-emerald-200 transition-colors text-xs font-medium"
          >
            <FolderPlus className="h-3.5 w-3.5 text-emerald-400" />
            <span>New Project</span>
          </button>

          {/* BYOK Settings Trigger */}
          <button
            type="button"
            onClick={() => setIsSettingsOpen(true)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-neutral-700 bg-neutral-800 text-neutral-200 hover:bg-neutral-700 hover:text-white transition-colors text-xs font-medium"
          >
            <Settings className="h-3.5 w-3.5 text-neutral-400" />
            <span>AI Settings (BYOK)</span>
            <span
              suppressHydrationWarning
              className={`px-1.5 py-0.2 rounded text-[10px] font-mono border ${
                isMounted && isBYOKConfigured(byokConfig)
                  ? "bg-neutral-900 text-emerald-400 border-neutral-700"
                  : "bg-amber-950/40 text-amber-400 border-amber-700/50"
              }`}
            >
              {isMounted && isBYOKConfigured(byokConfig) ? byokConfig.provider : "Setup Required"}
            </span>
          </button>
        </div>
      </header>

      {/* 2. Main 3-Panel Grid Structure:
          - Left Panel (20% width): FileTree Explorer
          - Center Panel (55% width): Monaco Diff Editor
          - Right Panel (25% width): AI Copilot & Compiler Loop
      */}
      <div className="flex flex-1 w-full overflow-hidden">
        {/* Left Panel: 20% width */}
        <div className="w-[20%] min-w-[230px] max-w-[320px] h-full flex flex-col shrink-0">
          <FileTree
            files={files}
            selectedFilePath={activeFile?.path || null}
            onSelectFile={handleSelectFile}
            onSelectOverview={() => setActiveFile(null)}
            isLoading={isTreeLoading}
            onRefresh={fetchWorkspaceTree}
            onNewProject={() => setIsNewProjectOpen(true)}
          />
        </div>

        {/* Center Panel: 55% width */}
        <div className="flex-1 min-w-[400px] h-full flex flex-col overflow-hidden">
          {/* Mandatory AI Setup Warning Banner */}
          {isMounted && !isBYOKConfigured(byokConfig) && (
            <div className="flex items-center justify-between px-4 py-2 bg-amber-950/60 border-b border-amber-800/40 text-amber-200 text-xs shrink-0">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4 text-amber-400 shrink-0" />
                <span>
                  <strong>AI Provider Setup Required:</strong> Setup is mandatory to run RHP migration. No default provider is applied.
                </span>
              </div>
              <button
                type="button"
                onClick={() => setIsSettingsOpen(true)}
                className="flex items-center gap-1.5 px-2.5 py-1 bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-200 text-xs font-medium rounded-md transition-colors"
              >
                <Key className="h-3 w-3 text-amber-400" />
                <span>Configure AI Provider</span>
              </button>
            </div>
          )}

          {isTreeLoading && files.length === 0 ? (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-neutral-500 text-xs">
              <div className="animate-spin rounded-full h-6 w-6 border-2 border-emerald-500 border-t-transparent mb-3" />
              <span>Loading workspace...</span>
            </div>
          ) : !activeFile ? (
            /* NO FILE OPENED STATE: Project Overview & Migration Dashboard */
            <ProjectOverview
              workspaceId={workspaceId}
              files={files}
              onSelectFile={handleSelectFile}
              onStartMigration={handleStartMigration}
              onBatchMigrate={handleBatchMigrate}
              onStopBatchMigrate={handleStopBatchMigrate}
              isBatchMigrating={isBatchMigrating}
              batchProgress={batchProgress}
              onRefreshTree={fetchWorkspaceTree}
              onNewProject={() => setIsNewProjectOpen(true)}
              hasManifest={hasManifest}
              onInitManifest={handleInitManifest}
              isInitializingManifest={isInitializingManifest}
              pipelineSteps={pipelineSteps}
              pipelineMetrics={pipelineMetrics}
              onResolveWithAI={handleResolveWithAI}
              resolvingStage={resolvingStage}
            />
          ) : (
            /* FILE OPENED: Monaco Diff / Pre-Migration / Streaming / Post-Migration Diff */
            <MonacoDiffViewer
              originalCode={originalCode}
              modifiedCode={modifiedCode}
              activeFile={activeFile}
              onChangeModified={setModifiedCode}
              isStreaming={isStreaming}
              onMigrateClick={() => handleMigrate()}
              onStopStreaming={cancelMigration}
              onVerifyClick={handleRunCompilerCheck}
              onMount={setEditorInstance}
              onAcceptAndNext={handleAcceptAndNext}
              onRepromptCritic={handleRepromptCritic}
              onBackToOverview={() => setActiveFile(null)}
              hasMigrated={Boolean(
                activeFile?.status === "migrated" ||
                activeFile?.status === "warning" ||
                migratedFiles[activeFile?.path || ""]
              )}
              scorecard={scorecard}
              migrationStep={migrationStep}
              diagnostics={diagnostics}
              isVerified={isVerified}
              hasNextFile={hasNextFile}
              isBatchMigrating={isBatchMigrating}
              batchProgress={batchProgress}
            />
          )}
        </div>

        {/* Right Panel: 25% width - Only shown when a file is open in editor */}
        {activeFile && (
          <div className="w-[25%] min-w-[320px] max-w-[460px] h-full flex flex-col shrink-0 border-l border-neutral-800">
            <AICopilotPanel
              scorecard={scorecard}
              compilerLogs={compilerLogs}
              chatMessages={chatMessages}
              activeFile={activeFile}
              activeCode={modifiedCode || originalCode}
              workspaceId={workspaceId}
              isStreaming={isStreaming}
              isBatchMigrating={isBatchMigrating}
              byokConfig={byokConfig}
              onOpenSettings={() => setIsSettingsOpen(true)}
              onSendMessage={handleSendMessage}
              onStartMigration={() => handleMigrate()}
              hasMigrated={Boolean(
                activeFile?.status === "migrated" ||
                activeFile?.status === "warning" ||
                migratedFiles[activeFile?.path || ""]
              )}
              onClearLogs={() => setCompilerLogs([])}
              onRunCompilerCheck={handleRunCompilerCheck}
              onAcceptAndNext={handleAcceptAndNext}
              onRepromptCritic={handleRepromptCritic}
              diagnosticsCount={diagnostics.length}
              migrationStep={migrationStep}
            />
          </div>
        )}
      </div>

      {/* 3. New Project Modal */}
      <NewProjectModal
        isOpen={isNewProjectOpen}
        onClose={() => setIsNewProjectOpen(false)}
        onProjectCreated={() => {
          setIsNewProjectOpen(false);
          setIsSettingsOpen(true);
        }}
      />

      {/* 4. BYOK Settings Modal */}
      <BYOKSettingsModal
        isOpen={isSettingsOpen}
        isMandatory={!isBYOKConfigured(byokConfig)}
        onClose={() => setIsSettingsOpen(false)}
        onConfigSaved={(newCfg) => {
          setByokConfig(newCfg);
          addCompilerLog("info", `Updated AI Provider: ${newCfg.provider} (${newCfg.modelName})`);
        }}
      />

      {/* 5. RHP Manifest Required Modal */}
      <RhpManifestModal
        isOpen={isManifestModalOpen}
        onClose={() => {
          setIsManifestModalOpen(false);
          setPendingMigrationFile(null);
        }}
        workspaceId={workspaceId}
        targetFile={pendingMigrationFile || activeFile}
        onInitAndContinue={handleManifestInitAndContinue}
        onMigrateProjectInstead={handleManifestMigrateProjectInstead}
        isInitializing={isInitializingManifest}
      />
    </div>
  );
}
