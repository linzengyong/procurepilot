import type { ThemeConfig } from 'antd';

export const FONT_SANS =
  '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", sans-serif';

export const appTheme: ThemeConfig = {
  token: {
    colorPrimary: '#0F766E',
    colorInfo: '#0F766E',
    colorSuccess: '#15803D',
    colorWarning: '#D97706',
    colorError: '#B42318',
    colorText: '#1B1F1D',
    colorTextSecondary: '#5C6570',
    colorTextTertiary: '#8A9199',
    colorTextQuaternary: '#A8AEB4',
    colorBgLayout: '#F6F6F3',
    colorBgContainer: '#FFFFFF',
    colorBgElevated: '#FFFFFF',
    colorBorder: '#D4D4CE',
    colorBorderSecondary: '#E5E5E0',
    colorFillAlter: '#F9F9F7',
    colorFillSecondary: '#F1F1ED',
    borderRadius: 10,
    borderRadiusLG: 12,
    borderRadiusSM: 8,
    fontFamily: FONT_SANS,
    fontSize: 14,
    controlHeight: 36,
    boxShadow: '0 1px 2px rgba(16, 24, 40, 0.04)',
    boxShadowSecondary: '0 8px 24px rgba(16, 24, 40, 0.06)',
    motionDurationMid: '0.18s',
    motionDurationSlow: '0.2s',
    wireframe: false,
  },
  components: {
    Button: {
      primaryShadow: 'none',
      defaultShadow: 'none',
      dangerShadow: 'none',
      fontWeight: 500,
    },
    Segmented: {
      trackBg: '#EEEEEA',
      itemSelectedBg: '#FFFFFF',
      itemSelectedColor: '#1B1F1D',
      itemColor: '#5C6570',
      itemHoverColor: '#1B1F1D',
      trackPadding: 3,
      borderRadius: 9,
    },
    Table: {
      headerBg: '#F9F9F7',
      headerColor: '#5C6570',
      borderColor: '#E5E5E0',
      rowHoverBg: '#FAFAF8',
      cellPaddingBlock: 10,
      cellPaddingInline: 12,
    },
    Tooltip: {
      colorBgSpotlight: '#1B1F1D',
      borderRadius: 8,
    },
    Input: {
      activeShadow: '0 0 0 3px rgba(15, 118, 110, 0.16)',
      hoverBorderColor: '#0F766E',
      activeBorderColor: '#0F766E',
    },
  },
};
