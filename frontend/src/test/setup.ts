/** 前端测试环境初始化：配置 DOM 断言和全局测试辅助功能。 */

import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => cleanup());
