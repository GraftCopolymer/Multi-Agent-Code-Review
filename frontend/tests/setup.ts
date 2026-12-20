import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";

// jsdom 没有 matchMedia：主题跟随系统需要
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }),
});

afterEach(() => {
  localStorage.clear();
});
