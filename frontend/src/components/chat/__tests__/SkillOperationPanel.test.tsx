/** Skill 状态面板测试：验证执行状态及安全摘要展示。 */

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import SkillOperationPanel from "../SkillOperationPanel";

describe("SkillOperationPanel", () => {
  it("shows the operation identifier and a readable activation action", () => {
    render(<SkillOperationPanel operations={[{ operationId: "op-123", type: "local_instruction_skill", status: "failed", summary: "未启用", errorCode: "skill_not_loadable", nextAction: "activate_skill" }]} />);
    expect(screen.getByText("操作 ID：op-123")).toBeInTheDocument();
    expect(screen.getByText("下一步：启用 Skill")).toBeInTheDocument();
  });
  it("renders nothing when there are no Skill operations", () => {
    const { container } = render(<SkillOperationPanel operations={[]} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("renders a pending confirmation operation", () => {
    render(
      <SkillOperationPanel
        operations={[
          {
            operationId: "op-1",
            type: "preview",
            status: "pending_confirmation",
            summary: "该 Skill 需要确认后才能继续。",
          },
        ]}
      />,
    );

    expect(screen.getByLabelText("Skill 操作")).toBeInTheDocument();
    expect(screen.getByText("等待确认")).toBeInTheDocument();
    expect(screen.getByText("该 Skill 需要确认后才能继续。")).toBeInTheDocument();
  });

  it("renders an actionable authentication-required state for remote Skills", () => {
    render(
      <SkillOperationPanel
        operations={[
          {
            operationId: "op-auth",
            type: "skillhub_service",
            status: "authentication_required",
            summary: "该 SkillHub 服务型 Skill 需要配置服务端访问凭据后才能运行。",
            skillRef: "@zcwl/multi-search-engine",
            provider: "skillhub",
            nextAction: "configure_credentials",
          },
        ]}
      />,
    );

    expect(screen.getByText("需要登录")).toBeInTheDocument();
    expect(screen.getByText("下一步：配置服务端凭据")).toBeInTheDocument();
    expect(screen.getByText("@zcwl/multi-search-engine")).toBeInTheDocument();
  });

  it("does not describe an active but unready local Skill as executable", () => {
    render(
      <SkillOperationPanel
        operations={[{
          operationId: "op-active",
          type: "local_package",
          status: "active",
          summary: "Skill 已启用，但不满足本地受控执行契约。",
          skillRef: "description-only@1.0.0",
        }]}
      />,
    );

    expect(screen.getByText("已启用，尚不可执行")).toBeInTheDocument();
  });

  it("distinguishes loaded instruction Skills from executed code", () => {
    render(
      <SkillOperationPanel
        operations={[{
          operationId: "op-loaded",
          type: "local_instruction_skill",
          status: "loaded",
          summary: "本地说明型 Skill 已加载；其内容是第三方资料，不会执行包内代码。",
          skillRef: "writing-guide@1.0.0",
          profile: "instruction_only_v1",
        }]}
      />,
    );

    expect(screen.getByText("指令已加载")).toBeInTheDocument();
    expect(screen.queryByText("已完成")).not.toBeInTheDocument();
    expect(screen.getByText("本地说明型 Skill 已加载；其内容是第三方资料，不会执行包内代码。"))
      .toBeInTheDocument();
    expect(screen.getByText("Profile: instruction_only_v1")).toBeInTheDocument();
  });

  it("explains isolated runtime setup and empty verified results", () => {
    render(
      <SkillOperationPanel
        operations={[
          {
            operationId: "op-runtime",
            type: "local_executable_skill",
            status: "failed",
            summary: "本地 Skill 未能在受控环境中完成执行。",
            errorCode: "sandbox_unavailable",
            nextAction: "configure_runtime",
          },
          {
            operationId: "op-empty",
            type: "local_executable_skill",
            status: "succeeded",
            summary: "本地 Skill 执行完成，未取得可验证来源。",
          },
        ]}
      />,
    );

    expect(screen.getByText("隔离运行环境未配置")).toBeInTheDocument();
    expect(screen.getByText("下一步：配置受控运行环境")).toBeInTheDocument();
    expect(screen.getByText("本地 Skill 执行完成，未取得可验证来源。")).toBeInTheDocument();
  });

  it("maps controlled execution failures to safe user-facing labels", () => {
    render(
      <SkillOperationPanel
        operations={[
          {
            operationId: "op-integrity",
            type: "local_executable_skill",
            status: "failed",
            summary: "本地 Skill 未能在受控环境中完成执行。",
            skillRef: "accepted-web-search@1.0.0",
            errorCode: "skill_integrity_mismatch",
          },
          {
            operationId: "op-output",
            type: "local_executable_skill",
            status: "failed",
            summary: "本地 Skill 未能在受控环境中完成执行。",
            errorCode: "invalid_skill_output",
          },
          {
            operationId: "op-timeout",
            type: "local_executable_skill",
            status: "failed",
            summary: "本地 Skill 未能在受控环境中完成执行。",
            errorCode: "skill_timeout",
          },
          {
            operationId: "op-execution",
            type: "local_executable_skill",
            status: "failed",
            summary: "本地 Skill 未能在受控环境中完成执行。",
            errorCode: "skill_execution_failed",
          },
          {
            operationId: "op-active",
            type: "local_executable_skill",
            status: "failed",
            summary: "本地 Skill 未能在受控环境中完成执行。",
            errorCode: "skill_not_active",
          },
        ]}
      />,
    );

    expect(screen.getByText("Skill 完整性校验失败")).toBeInTheDocument();
    expect(screen.getByText("Skill 返回格式不符合协议")).toBeInTheDocument();
    expect(screen.getByText("Skill 执行超时")).toBeInTheDocument();
    expect(screen.getByText("Skill 执行失败")).toBeInTheDocument();
    expect(screen.getByText("指定 Skill 未启用或不可执行")).toBeInTheDocument();
    expect(screen.getByText("accepted-web-search@1.0.0")).toBeInTheDocument();
  });

  it("does not expose topology diagnostic internals", () => {
    render(
      <SkillOperationPanel
        operations={[{
          operationId: "op-topology",
          type: "local_executable_skill",
          status: "failed",
          summary: "本地 Skill 未能在受控环境中完成执行。",
          errorCode: "network_policy_unavailable",
          nextAction: "configure_runtime",
        }]}
      />,
    );

    expect(screen.getByText("受控公网出口未配置")).toBeInTheDocument();
    expect(screen.queryByText("unknown_private_peer")).not.toBeInTheDocument();
  });
});
