import type { ReactElement, ReactNode } from 'react';
import { render, type RenderOptions, type RenderResult } from '@testing-library/react';
import { App as AntdApp, ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { vi } from 'vitest';
import { appTheme } from '../theme';

export function TestProviders({ children }: { children: ReactNode }) {
  return (
    <ConfigProvider theme={appTheme} locale={zhCN}>
      <AntdApp>{children}</AntdApp>
    </ConfigProvider>
  );
}

export function renderWithProviders(
  ui: ReactElement,
  options?: Omit<RenderOptions, 'wrapper'>,
): RenderResult {
  return render(ui, { wrapper: TestProviders, ...options });
}

export function forbidNetwork() {
  const fetchSpy = vi.fn(() => {
    throw new Error('network access is forbidden in M5a preview');
  });
  Object.defineProperty(globalThis, 'fetch', {
    writable: true,
    value: fetchSpy,
  });
  return fetchSpy;
}
