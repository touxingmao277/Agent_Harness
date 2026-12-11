/**
 * Skill 操作状态面板：展示暂存、预检、执行和失败状态。
 * 面板只呈现后端返回的安全摘要，不暴露本地路径、密钥或原始异常。
 */
import { CircleAlert, CircleCheck, LoaderCircle } from "lucide-react";
import { SkillOperation } from "@/lib/types";

interface Props {
  operations: SkillOperation[];
}

const statusLabels: Record<string, string> = {
  installed_disabled: "已下载，尚未启用",
  pending_confirmation: "等待确认",
  preview_ready: "预检就绪",
  enabled: "已启用",
  active: "已启用",
  running: "正在受控执行",
  authentication_required: "需要登录",
  registry_disabled: "注册能力未启用",
  preflight_failed: "预检失败",
  succeeded: "已完成",
  loaded: "指令已加载",
  failed: "失败",
  rejected: "已拒绝",
};

const nextActionLabels: Record<string, string> = {
  configure_credentials: "配置服务端凭据",
  configure_skillhub: "配置 SkillHub CLI",
  enable_skill_registry: "启用 Skill 注册能力",
  confirm_preflight: "确认预检",
  retry: "重试",
  configure_runtime: "配置受控运行环境",
  activate_skill: "启用 Skill",
  start_local_skill_topology: "启动受控运行环境",
  check_local_resources: "检查本地资源",
  restage_skill: "重新下载并预检 Skill",
  reduce_skill_content: "缩减 Skill 内容",
  run_supported_profile: "使用受支持的运行方式",
};

const errorLabels: Record<string, string> = {
  sandbox_unavailable: "隔离运行环境未配置",
  network_policy_unavailable: "受控公网出口未配置",
  dependencies_unsupported: "Skill 依赖暂不受支持",
  skill_integrity_mismatch: "Skill 完整性校验失败",
  invalid_skill_output: "Skill 返回格式不符合协议",
  skill_timeout: "Skill 执行超时",
  skill_execution_failed: "Skill 执行失败",
  skill_not_active: "指定 Skill 未启用或不可执行",
  skill_not_loadable: "指定 Skill 未启用或不可加载",
  instruction_only: "该 Skill 仅能作为指令加载",
  profile_unknown: "Skill 能力类型不受支持",
  skill_content_hash_mismatch: "Skill 内容已变化，需要重新预检",
  skill_content_too_large: "Skill 说明正文超过安全上限",
  skill_resource_path_invalid: "Skill 资源路径不合法",
  skill_resource_type_unsupported: "Skill 资源类型不允许读取",
  skill_resource_too_large: "Skill 资源超过安全上限",
};

const diagnosticLabels: Record<string, string> = {
  proxy_not_ready: "受控网络代理未验证",
  docker_unavailable: "Docker 不可用",
  runtime_timeout: "运行环境响应超时",
};

function operationLabel(operation: SkillOperation): string {
  if (operation.errorCode && errorLabels[operation.errorCode]) {
    return errorLabels[operation.errorCode];
  }
  if (operation.status === "active" && operation.type === "local_package") {
    return "已启用，尚不可执行";
  }
  if (operation.status === "loaded" && operation.type === "local_instruction_skill") {
    return "指令已加载";
  }
  return statusLabels[operation.status] ?? operation.status;
}

function StatusIcon({ status }: { status: string }) {
  if (status === "enabled" || status === "active" || status === "preview_ready" || status === "succeeded" || status === "loaded") {
    return <CircleCheck size={14} className="shrink-0 text-[var(--success)]" aria-hidden="true" />;
  }
  if (status === "failed" || status === "rejected" || status === "preflight_failed") {
    return <CircleAlert size={14} className="shrink-0 text-[var(--error)]" aria-hidden="true" />;
  }
  return <LoaderCircle size={14} className="shrink-0 text-[var(--warning)]" aria-hidden="true" />;
}

export default function SkillOperationPanel({ operations }: Props) {
  if (operations.length === 0) return null;

  return (
    <section aria-label="Skill 操作" className="mt-3 border-t border-[var(--hairline)] pt-3 text-xs text-[var(--body)]">
      <p className="font-medium text-[var(--ink)]">Skill 操作</p>
      <ul className="mt-2 space-y-2">
        {operations.map((operation) => (
          <li key={`${operation.operationId}-${operation.status}`} className="flex items-start gap-2">
            <StatusIcon status={operation.status} />
            <div className="min-w-0">
              <p className="font-medium text-[var(--ink)]">{operationLabel(operation)}</p>
              <p className="mt-0.5 text-[var(--muted)]">{operation.summary}</p>
              {operation.operationId && <p className="mt-1 font-mono text-[var(--muted)]">操作 ID：{operation.operationId}</p>}
              {operation.skillRef && <p className="mt-0.5 font-mono text-[var(--muted)]">{operation.skillRef}</p>}
              {operation.profile && <p className="mt-0.5 font-mono text-[var(--muted)]">Profile: {operation.profile}</p>}
              {operation.adapterRef && <p className="mt-0.5 font-mono text-[var(--muted)]">Adapter: {operation.adapterRef}</p>}
              {operation.nextAction && operation.nextAction !== "none" && (
                <p className="mt-1 text-[var(--ink)]">下一步：{nextActionLabels[operation.nextAction] ?? "检查运行状态或联系管理员"}</p>
              )}
              {operation.diagnosticCode && <p className="mt-1 text-[var(--muted)]">诊断：{diagnosticLabels[operation.diagnosticCode] ?? "本地依赖状态未知"}</p>}
              {operation.executionStatus && <p className="mt-1 text-[var(--muted)]">执行：{operation.executionStatus}</p>}
              {operation.cleanupStatus && <p className="mt-1 text-[var(--muted)]">清理：{operation.cleanupStatus}</p>}
              {operation.errorId && <p className="mt-1 font-mono text-[var(--muted)]">错误 ID：{operation.errorId}</p>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
