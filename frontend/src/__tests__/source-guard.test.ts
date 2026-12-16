import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

const FRONTEND_DIR = process.cwd();
const SRC_DIR = path.join(FRONTEND_DIR, 'src');
const INDEX_HTML = path.join(FRONTEND_DIR, 'index.html');
const PACKAGE_JSON = path.join(FRONTEND_DIR, 'package.json');
const PACKAGE_LOCK = path.join(FRONTEND_DIR, 'package-lock.json');

const CODE_EXTENSIONS = new Set(['.ts', '.tsx', '.css']);
const EXCLUDED_DIRS = new Set(['__tests__', 'test']);

function collectSourceFiles(dir: string, acc: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (EXCLUDED_DIRS.has(entry.name)) {
        continue;
      }
      collectSourceFiles(path.join(dir, entry.name), acc);
      continue;
    }
    const extension = path.extname(entry.name);
    if (CODE_EXTENSIONS.has(extension) && !entry.name.includes('.test.')) {
      acc.push(path.join(dir, entry.name));
    }
  }
  return acc;
}

describe('source guard', () => {
  const files = collectSourceFiles(SRC_DIR);
  const fileContents = files.map((file) => ({
    file,
    relative: path.relative(FRONTEND_DIR, file).replaceAll('\\', '/'),
    text: fs.readFileSync(file, 'utf8'),
  }));
  const allSource = fileContents.map((item) => item.text).join('\n');

  it('scans all non-test source files', () => {
    expect(files.length).toBeGreaterThan(15);
    expect(fileContents.some((item) => item.relative === 'src/App.tsx')).toBe(true);
    expect(fileContents.some((item) => item.relative.includes('__tests__'))).toBe(false);
  });

  it('forbids unsafe HTML injection and eval primitives', () => {
    const forbidden = [
      'dangerouslySetInnerHTML',
      'innerHTML',
      'outerHTML',
      'document.write',
      'eval(',
      'new Function',
    ];
    for (const pattern of forbidden) {
      const offenders = fileContents
        .filter((item) => item.text.includes(pattern))
        .map((item) => item.relative);
      expect(offenders, `forbidden pattern ${pattern} found`).toEqual([]);
    }
  });

  it('forbids network primitives in the M5a preview source', () => {
    const forbidden = ['fetch(', 'XMLHttpRequest', 'EventSource'];
    for (const pattern of forbidden) {
      const offenders = fileContents
        .filter((item) => item.text.includes(pattern))
        .map((item) => item.relative);
      expect(offenders, `forbidden network pattern ${pattern} found`).toEqual([]);
    }
    expect(allSource).not.toContain('import.meta.env');
    expect(allSource).not.toContain('process.env');
  });

  it('does not reference external http(s) resources or external page assets', () => {
    for (const item of fileContents) {
      expect(item.text, `${item.relative} contains http://`).not.toContain('http://');
      expect(item.text, `${item.relative} contains https://`).not.toContain('https://');
    }
    const indexHtml = fs.readFileSync(INDEX_HTML, 'utf8');
    expect(indexHtml).toContain('lang="zh-CN"');
    expect(indexHtml).toContain('<title>ProcurePilot · 受控采购 Agent</title>');
    expect(indexHtml).not.toContain('http://');
    expect(indexHtml).not.toContain('https://');
    expect(indexHtml).not.toContain('<link');
    expect(indexHtml).not.toContain('<img');
    expect(indexHtml).not.toContain('<script src');
  });

  it('uses the approved UI stack in real source files', () => {
    expect(allSource).toContain("from '@ant-design/x'");
    expect(allSource).toContain("from '@xyflow/react'");
    expect(allSource).toContain("from 'antd'");
  });

  it('locks exact dependency versions and required package metadata', () => {
    const pkg = JSON.parse(fs.readFileSync(PACKAGE_JSON, 'utf8')) as {
      private: boolean;
      type: string;
      engines: { node: string };
      scripts: Record<string, string>;
      dependencies: Record<string, string>;
      devDependencies: Record<string, string>;
    };

    expect(pkg.private).toBe(true);
    expect(pkg.type).toBe('module');
    expect(pkg.engines.node).toBe('>=22.12.0');
    expect(pkg.scripts).toMatchObject({
      dev: 'vite',
      build: 'tsc --noEmit && vite build',
      preview: 'vite preview',
      typecheck: 'tsc --noEmit',
      test: 'vitest run',
      'test:watch': 'vitest',
    });

    expect(pkg.dependencies).toEqual({
      '@ant-design/x': '2.10.0',
      '@xyflow/react': '13.1.0',
      antd: '6.7.4',
      react: '19.3.1',
      'react-dom': '19.3.1',
    });
    expect(pkg.devDependencies).toEqual({
      '@testing-library/dom': '10.4.2',
      '@testing-library/jest-dom': '8.0.0',
      '@testing-library/react': '16.3.3',
      '@types/node': '24.19.5',
      '@types/react': '19.3.4',
      '@types/react-dom': '19.3.0',
      '@vitejs/plugin-react': '5.2.0',
      jsdom: '31.3.0',
      typescript: '5.9.3',
      vite: '7.3.8',
      vitest: '5.1.2',
    });

    const forbiddenPackages = [
      'eslint',
      'prettier',
      'tailwindcss',
      'axios',
      'redux',
      '@reduxjs/toolkit',
      'echarts',
      'chart.js',
      'recharts',
      '@ant-design/icons',
    ];
    const declared = { ...pkg.dependencies, ...pkg.devDependencies };
    for (const name of forbiddenPackages) {
      expect(declared).not.toHaveProperty(name);
    }

    const lock = JSON.parse(fs.readFileSync(PACKAGE_LOCK, 'utf8')) as {
      lockfileVersion: number;
      packages: Record<string, { version?: string }>;
    };
    expect(lock.lockfileVersion).toBe(3);
    expect(lock.packages['node_modules/react']?.version).toBe('19.3.1');
    expect(lock.packages['node_modules/@ant-design/x']?.version).toBe('2.10.0');
    expect(lock.packages['node_modules/@xyflow/react']?.version).toBe('13.1.0');
    expect(lock.packages['node_modules/antd']?.version).toBe('6.7.4');
    expect(lock.packages['node_modules/@ant-design/icons']?.version).toBeTruthy();
  });
});
