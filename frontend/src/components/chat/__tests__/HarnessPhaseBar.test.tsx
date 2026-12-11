/** 任务阶段栏测试：验证当前阶段和状态显示。 */

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import HarnessPhaseBar from "../HarnessPhaseBar";

describe("HarnessPhaseBar", () => {
  it("shows the received phase without marking unobserved phases complete", () => {
    render(<HarnessPhaseBar phase="executing" phaseLabel="执行中" visible />);
    expect(screen.getByRole("status")).toHaveTextContent("执行中");
    expect(screen.queryByText("思考")).not.toBeInTheDocument();
    expect(screen.queryByText("规划")).not.toBeInTheDocument();
  });
});
