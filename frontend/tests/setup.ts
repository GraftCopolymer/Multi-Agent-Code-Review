import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";

// jsdom 没有 ResizeObserver：AntD Tabs 等组件需要
class ResizeObserverStub {
  observe = vi.fn();
  unobserve = vi.fn();
  disconnect = vi.fn();
}
Object.defineProperty(window, "ResizeObserver", { writable: true, value: ResizeObserverStub });
Object.defineProperty(global, "ResizeObserver", { writable: true, value: ResizeObserverStub });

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
