import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
  type McpUiHostContext,
} from '@modelcontextprotocol/ext-apps';

type TabKey = 'models' | 'activity' | 'advanced';
type ThinkingMode = 'default' | 'off' | 'low' | 'medium' | 'high';

interface ProfileItem {
  id: string;
  name: string;
  provider: string;
  base_url: string;
  model: string;
  thinking_mode?: ThinkingMode;
  temperature: number;
  max_tokens: number;
  model_timeout_seconds: number;
  use_env_proxy: boolean;
  is_active: boolean;
  api_key_configured: boolean;
  api_key_source: string;
  api_key_masked: string;
}

interface ProviderTemplate {
  id: string;
  label: string;
  provider: string;
  base_url: string;
  model: string;
  use_env_proxy: boolean;
  requires_api_key: boolean;
}

interface UsageTotals {
  attempts?: number;
  completed?: number;
  failed?: number;
  input_tokens?: number;
  cache_read_tokens?: number;
  output_tokens?: number;
  thinking_tokens?: number;
  total_tokens?: number;
}

interface RecentEvent {
  conversation_id?: string;
  time?: number;
  status?: string;
  previous_title?: string;
  title?: string;
  reason?: string;
  message?: string;
  skip_reason?: string;
}

interface AppConfig {
  enabled: boolean;
  active_profile: string;
  provider: string;
  base_url: string;
  model: string;
  thinking_mode?: ThinkingMode;
  temperature: number;
  max_tokens: number;
  model_timeout_seconds: number;
  use_env_proxy: boolean;
  recent_turns: number;
  max_context_chars: number;
  max_parallel_workers: number;
  allow_pbtxt_fallback: boolean;
  api_key_configured: boolean;
  api_key_source: string;
  api_key_masked: string;
  profiles: ProfileItem[];
}

interface AppStatePayload {
  initialTab?: TabKey;
  config: AppConfig;
  data_dir: string;
  tracked_conversations: number;
  recent_events: RecentEvent[];
  usage: {
    days: string[];
    totals: UsageTotals;
    by_model: Record<string, UsageTotals>;
  };
  provider_templates: ProviderTemplate[];
  categories: Array<{ emoji: string; label: string }>;
}

interface EditorDraft {
  mode: 'create' | 'edit';
  id: string;
  name: string;
  provider: string;
  base_url: string;
  model: string;
  thinking_mode: ThinkingMode;
  api_key: string;
  show_key: boolean;
  clear_api_key: boolean;
  has_existing_key: boolean;
  existing_key_masked: string;
  temperature: string;
  max_tokens: string;
  model_timeout_seconds: string;
  use_env_proxy: boolean;
}

interface TestBannerState {
  target: string;
  ok: boolean;
  text: string;
}

const THINKING_LABELS: Record<ThinkingMode, string> = {
  off: '关闭思考（最快）',
  default: '跟随默认',
  low: '低强度思考',
  medium: '中等思考',
  high: '深度思考',
};

const rootEl = document.getElementById('app') as HTMLElement;
const app = new App({ name: 'stack-agy-title', version: '0.2.0' }, {});

let connected = false;
let busy = false;
let activeTab: TabKey = 'models';
let stateData: AppStatePayload | null = null;
let editor: EditorDraft | null = null;
let confirmDeleteId: string | null = null;
let statusNotice: { kind: 'ok' | 'err' | 'info'; text: string } | null = null;
let testBanner: TestBannerState | null = null;
let noticeTimer: number | null = null;

function esc(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function brandMiniIcon(): string {
  return `
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" style="flex-shrink:0">
      <circle cx="12" cy="12" r="9.75" stroke="var(--text-main)" stroke-opacity="0.22" stroke-width="1.85" />
      <path d="M 14.52 2.58 A 9.75 9.75 0 1 0 21.42 9.48" stroke="var(--text-main)" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" />
      <line x1="18.6" y1="3.6" x2="18.6" y2="7.2" stroke="var(--text-main)" stroke-width="1.85" stroke-linecap="round" />
      <line x1="16.8" y1="5.4" x2="20.4" y2="5.4" stroke="var(--text-main)" stroke-width="1.85" stroke-linecap="round" />
      <line x1="7.5" y1="10.2" x2="10.4" y2="10.2" stroke="var(--text-main)" stroke-width="1.85" stroke-linecap="round" />
      <line x1="12.6" y1="10.2" x2="16.5" y2="10.2" stroke="var(--text-main)" stroke-width="1.85" stroke-linecap="round" />
      <line x1="7.5" y1="14.2" x2="14.8" y2="14.2" stroke="var(--text-main)" stroke-width="1.85" stroke-linecap="round" />
    </svg>
  `;
}

function iconSliders(): string {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>';
}

function iconActivity(): string {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>';
}

function iconSettings(): string {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>';
}

function iconRefresh(): string {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>';
}

function thinkingLabel(mode?: string): string {
  const m = (mode || 'default') as ThinkingMode;
  return THINKING_LABELS[m] || '跟随默认';
}

function showNotice(kind: 'ok' | 'err' | 'info', text: string): void {
  statusNotice = { kind, text };
  if (noticeTimer !== null) {
    window.clearTimeout(noticeTimer);
  }
  noticeTimer = window.setTimeout(() => {
    statusNotice = null;
    render();
  }, 4500);
  render();
}

function applyPayload(payload: Partial<AppStatePayload> | null | undefined): void {
  if (!payload || !payload.config) return;
  stateData = payload as AppStatePayload;
  if (payload.initialTab === 'models' || payload.initialTab === 'activity' || payload.initialTab === 'advanced') {
    activeTab = payload.initialTab;
  }
}

async function callServer<T = AppStatePayload>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  const res = await app.callServerTool({ name, arguments: args });
  if (res?.isError) {
    const msg = Array.isArray(res.content)
      ? res.content.map((c) => ('text' in c && typeof c.text === 'string' ? c.text : '')).join(' ')
      : '调用失败';
    throw new Error(msg || '调用失败');
  }
  return (res?.structuredContent ?? {}) as T;
}

async function refreshState(): Promise<void> {
  const payload = await callServer<AppStatePayload>('app_get_state', {});
  applyPayload(payload);
}

function formatTime(epochSec?: number): string {
  if (!epochSec) return '—';
  const dt = new Date(epochSec * 1000);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

function formatNum(value?: number): string {
  return Number(value || 0).toLocaleString('zh-CN');
}

function renderStatusBadge(status?: string): { cls: string; label: string } {
  switch (status) {
    case 'renamed':
      return { cls: 'ok', label: '已重命名' };
    case 'kept':
      return { cls: 'accent', label: '保持原标题' };
    case 'locked':
    case 'manual_title':
      return { cls: 'warn', label: '已锁定' };
    case 'unconfigured_api_key':
      return { cls: 'warn', label: '未配置 Key' };
    case 'error':
      return { cls: 'danger', label: '出错' };
    default:
      return { cls: '', label: status || '事件' };
  }
}

function openCreateEditor(): void {
  editor = {
    mode: 'create',
    id: '',
    name: '',
    provider: 'deepseek',
    base_url: 'https://api.deepseek.com',
    model: 'deepseek-chat',
    thinking_mode: 'off',
    api_key: '',
    show_key: false,
    clear_api_key: false,
    has_existing_key: false,
    existing_key_masked: '',
    temperature: '0.2',
    max_tokens: '256',
    model_timeout_seconds: '30',
    use_env_proxy: true,
  };
  testBanner = null;
  render();
}

function openEditEditor(profile: ProfileItem): void {
  editor = {
    mode: 'edit',
    id: profile.id,
    name: profile.name,
    provider: profile.provider,
    base_url: profile.base_url,
    model: profile.model,
    thinking_mode: (profile.thinking_mode || 'default') as ThinkingMode,
    api_key: '',
    show_key: false,
    clear_api_key: false,
    has_existing_key: profile.api_key_configured,
    existing_key_masked: profile.api_key_masked,
    temperature: String(profile.temperature),
    max_tokens: String(profile.max_tokens),
    model_timeout_seconds: String(profile.model_timeout_seconds),
    use_env_proxy: profile.use_env_proxy,
  };
  testBanner = null;
  render();
}

function syncEditorFromDom(): void {
  if (!editor) return;
  const val = (id: string) => (document.getElementById(id) as HTMLInputElement | HTMLSelectElement | null)?.value ?? '';
  const checked = (id: string) => Boolean((document.getElementById(id) as HTMLInputElement | null)?.checked);
  editor.name = val('ed-name');
  editor.provider = val('ed-provider');
  editor.model = val('ed-model');
  editor.base_url = val('ed-base-url');
  const rawThinking = val('ed-thinking') as ThinkingMode;
  if (rawThinking === 'default' || rawThinking === 'off' || rawThinking === 'low' || rawThinking === 'medium' || rawThinking === 'high') {
    editor.thinking_mode = rawThinking;
  }
  editor.api_key = val('ed-api-key');
  editor.temperature = val('ed-temp');
  editor.max_tokens = val('ed-max-tokens');
  editor.model_timeout_seconds = val('ed-timeout');
  editor.use_env_proxy = checked('ed-proxy');
  editor.clear_api_key = checked('ed-clear-key');
}

function formatTestResult(res: {
  ok?: boolean;
  model?: string;
  latency_ms?: number;
  thinking_mode?: string;
  thinking_tokens?: number;
  error?: string;
}): string {
  if (!res.ok) {
    return `连通失败 · ${res.error || '未知错误'}`;
  }
  const tMode = thinkingLabel(res.thinking_mode);
  const tTok = Number(res.thinking_tokens || 0);
  return `连通成功 · ${res.model || ''} · ${res.latency_ms ?? 0} ms · 思考模式：${tMode} · 思考 Token：${tTok}`;
}

function renderModelsTab(cfg: AppConfig, templates: ProviderTemplate[]): string {
  const activeProfile = cfg.profiles.find((p) => p.id === cfg.active_profile) || cfg.profiles[0];
  const activeThinking = activeProfile?.thinking_mode || cfg.thinking_mode || 'default';
  const keyText = cfg.api_key_configured ? cfg.api_key_masked || '已配置' : '未配置';
  const keySub = cfg.api_key_configured
    ? cfg.api_key_source === 'env'
      ? '读取自环境变量'
      : '本机 0600 隔离保存'
    : '后台自动命名未启用';

  const activeBanner =
    testBanner && testBanner.target === 'active'
      ? `<div class="notice-banner ${testBanner.ok ? 'ok' : 'err'}">${esc(testBanner.text)}</div>`
      : '';

  const profilesHtml = cfg.profiles
    .map((p) => {
      const itemBanner =
        testBanner && testBanner.target === p.id
          ? `<div class="notice-banner ${testBanner.ok ? 'ok' : 'err'}">${esc(testBanner.text)}</div>`
          : '';
      const deleteControls =
        confirmDeleteId === p.id
          ? `
            <button class="btn sm danger" data-action="confirm-delete" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>确认删除</button>
            <button class="btn sm subtle" data-action="cancel-delete" ${busy ? 'disabled' : ''}>取消</button>
          `
          : `
            <button class="btn sm subtle" data-action="ask-delete" data-id="${esc(p.id)}" ${busy || cfg.profiles.length <= 1 ? 'disabled' : ''}>删除</button>
          `;

      return `
        <div class="grouped-row ${p.is_active ? 'active-row' : ''}">
          <div class="grouped-info">
            <div class="grouped-title">
              <span>${esc(p.name)}</span>
              ${p.is_active ? '<span class="badge accent">当前生效</span>' : ''}
              <span class="badge">${esc(p.provider)}</span>
              <span class="badge">${esc(thinkingLabel(p.thinking_mode))}</span>
            </div>
            <div class="grouped-desc mono">${esc(p.model)} · ${esc(p.base_url)}</div>
            <div class="grouped-desc">密钥：${p.api_key_configured ? esc(p.api_key_masked || '已配置') : '未配置'} · 代理：${p.use_env_proxy ? '遵循环境' : '直连'}</div>
            ${itemBanner}
          </div>
          <div class="row">
            ${p.is_active ? '' : `<button class="btn sm primary" data-action="switch-profile" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>设为当前</button>`}
            <button class="btn sm" data-action="test-profile" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>测试</button>
            <button class="btn sm" data-action="edit-profile" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>编辑</button>
            ${deleteControls}
          </div>
        </div>
      `;
    })
    .join('');

  let editorHtml = '';
  if (editor) {
    const edBanner =
      testBanner && testBanner.target === 'editor'
        ? `<div class="notice-banner ${testBanner.ok ? 'ok' : 'err'}">${esc(testBanner.text)}</div>`
        : '';
    const chipsHtml = templates
      .map(
        (tpl) =>
          `<button type="button" class="chip-btn" data-action="apply-template" data-tpl="${esc(tpl.id)}">${esc(tpl.label)}</button>`,
      )
      .join('');
    const keyPlaceholder = editor.has_existing_key
      ? `留空保留现有密钥 (${editor.existing_key_masked || '已配置'})`
      : '输入接口 API Key（本地 Ollama 可留空）';

    editorHtml = `
      <section class="card stack-md">
        <div class="row-between">
          <div>
            <div class="card-title">${editor.mode === 'create' ? '新增模型预设' : `编辑预设 · ${esc(editor.name)}`}</div>
            <div class="card-subtitle">支持 DeepSeek、OpenAI、OpenRouter、本地 Ollama 及自定义网关</div>
          </div>
          <button type="button" class="btn sm subtle" data-action="close-editor">收起</button>
        </div>

        <div class="template-chips">${chipsHtml}</div>

        <div class="grid-2">
          <div class="field">
            <label for="ed-name">预设名称</label>
            <input id="ed-name" type="text" value="${esc(editor.name)}" placeholder="例如：DeepSeek 官方 / 公司网关" />
          </div>
          <div class="field">
            <label for="ed-model">模型名称 (Model)</label>
            <input id="ed-model" class="mono" type="text" value="${esc(editor.model)}" placeholder="deepseek-chat" />
          </div>
        </div>

        <div class="field">
          <label for="ed-base-url">接口地址 (Base URL)</label>
          <input id="ed-base-url" class="mono" type="text" value="${esc(editor.base_url)}" placeholder="https://api.deepseek.com" />
        </div>

        <div class="field">
          <label for="ed-thinking">思考模式 (Thinking)</label>
          <select id="ed-thinking">
            <option value="off" ${editor.thinking_mode === 'off' ? 'selected' : ''}>关闭思考（最快 · 推荐标题场景）</option>
            <option value="default" ${editor.thinking_mode === 'default' ? 'selected' : ''}>跟随模型默认</option>
            <option value="low" ${editor.thinking_mode === 'low' ? 'selected' : ''}>低强度思考</option>
            <option value="medium" ${editor.thinking_mode === 'medium' ? 'selected' : ''}>中等思考</option>
            <option value="high" ${editor.thinking_mode === 'high' ? 'selected' : ''}>深度思考</option>
          </select>
          <div class="field-hint">标题生成仅需输出极短 JSON，关闭思考可显著降低延迟并节省 Token；遇到不支持该参数的网关会自动回退。</div>
        </div>

        <div class="field">
          <label for="ed-api-key">API Key（仅存本机 0600 文件，不传给对话模型）</label>
          <div class="row" style="flex-wrap:nowrap;">
            <input id="ed-api-key" class="mono" type="${editor.show_key ? 'text' : 'password'}" value="${esc(editor.api_key)}" placeholder="${esc(keyPlaceholder)}" />
            <button type="button" class="btn sm subtle" data-action="toggle-show-key">${editor.show_key ? '隐藏' : '显示'}</button>
          </div>
          ${
            editor.has_existing_key
              ? `<label class="checkbox-row" style="margin-top:4px;"><input id="ed-clear-key" type="checkbox" ${editor.clear_api_key ? 'checked' : ''} /> 清空该预设已保存的 API Key</label>`
              : '<input id="ed-clear-key" type="checkbox" style="display:none" />'
          }
        </div>

        <div class="grid-2">
          <div class="field">
            <label for="ed-provider">服务商标识 (Provider)</label>
            <input id="ed-provider" class="mono" type="text" value="${esc(editor.provider)}" placeholder="deepseek" />
          </div>
          <div class="field">
            <label for="ed-temp">Temperature (0.0～1.5)</label>
            <input id="ed-temp" type="number" step="0.1" min="0" max="1.5" value="${esc(editor.temperature)}" />
          </div>
          <div class="field">
            <label for="ed-max-tokens">Max Tokens (64～4096)</label>
            <input id="ed-max-tokens" type="number" min="64" max="4096" value="${esc(editor.max_tokens)}" />
          </div>
          <div class="field">
            <label for="ed-timeout">请求超时秒数 (10～180)</label>
            <input id="ed-timeout" type="number" min="10" max="180" value="${esc(editor.model_timeout_seconds)}" />
          </div>
        </div>

        <label class="checkbox-row">
          <input id="ed-proxy" type="checkbox" ${editor.use_env_proxy ? 'checked' : ''} />
          遵循系统环境代理变量（HTTPS_PROXY / HTTP_PROXY）
        </label>

        ${edBanner}

        <div class="row-between" style="padding-top:10px;border-top:1px solid var(--border-color);">
          <button type="button" class="btn subtle" data-action="test-editor" ${busy ? 'disabled' : ''}>测试此配置</button>
          <div class="row">
            <button type="button" class="btn" data-action="save-editor" data-activate="false" ${busy ? 'disabled' : ''}>保存</button>
            <button type="button" class="btn primary" data-action="save-editor" data-activate="true" ${busy ? 'disabled' : ''}>保存并切换</button>
          </div>
        </div>
      </section>
    `;
  }

  return `
    <div class="stack-lg">
      <div class="kpi-strip">
        <div class="kpi-cell">
          <div class="kpi-value mono" title="${esc(cfg.model)}">${esc(cfg.model)}</div>
          <div class="kpi-label">当前模型</div>
          <div class="kpi-sub">${esc(activeProfile?.name || '默认配置')}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-value">${esc(thinkingLabel(activeThinking).replace('（最快）', ''))}</div>
          <div class="kpi-label">思考模式</div>
          <div class="kpi-sub">${activeThinking === 'off' ? '最快响应模式' : '兼容自动回退'}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-value mono">${esc(keyText)}</div>
          <div class="kpi-label">密钥状态</div>
          <div class="kpi-sub">${esc(keySub)}</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-value">${cfg.enabled ? '运行中' : '已暂停'}</div>
          <div class="kpi-label">后台自动命名</div>
          <div class="kpi-sub">超时上限 ${esc(cfg.model_timeout_seconds)}s</div>
        </div>
      </div>

      <section class="card">
        <div class="row-between">
          <div class="grouped-info">
            <div class="card-title">${esc(activeProfile?.name || '默认配置')} · <span class="mono">${esc(cfg.model)}</span></div>
            <div class="card-subtitle mono">${esc(cfg.base_url)}</div>
          </div>
          <button type="button" class="btn primary" data-action="test-active" ${busy ? 'disabled' : ''}>测试连通性</button>
        </div>
        <div class="row" style="margin-top:12px;">
          <span class="badge accent">${esc(cfg.provider)}</span>
          <span class="badge">${esc(thinkingLabel(activeThinking))}</span>
          <span class="badge">${cfg.use_env_proxy ? '遵循环境代理' : '直连'}</span>
          <span class="badge">Temperature ${esc(cfg.temperature)}</span>
        </div>
        ${activeBanner}
      </section>

      <section class="card card-flush">
        <div class="card-flush-head">
          <div>
            <div class="card-title">多模型预设 (${cfg.profiles.length})</div>
            <div class="card-subtitle">点击「设为当前」后，下一轮 Stop Hook 与 CLI 自动生效</div>
          </div>
          <button type="button" class="btn primary sm" data-action="open-create" ${busy ? 'disabled' : ''}>+ 新增预设</button>
        </div>
        <div class="grouped-list">${profilesHtml}</div>
      </section>

      ${editorHtml}
    </div>
  `;
}

function renderActivityTab(data: AppStatePayload): string {
  const totals = data.usage?.totals || {};
  const attempts = Number(totals.attempts || 0);
  const completed = Number(totals.completed || 0);
  const rate = attempts > 0 ? `${Math.round((completed / attempts) * 100)}%` : '—';

  const byModelEntries = Object.entries(data.usage?.by_model || {});
  const byModelHtml = byModelEntries.length
    ? `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>模型</th>
              <th class="num-col">成功 / 总数</th>
              <th class="num-col">总 Token</th>
              <th class="num-col">缓存命中</th>
              <th class="num-col">思考 Token</th>
            </tr>
          </thead>
          <tbody>
            ${byModelEntries
              .map(
                ([key, item]) => `
                  <tr>
                    <td class="mono">${esc(key)}</td>
                    <td class="num-col mono">${formatNum(item.completed)} / ${formatNum(item.attempts)}</td>
                    <td class="num-col mono">${formatNum(item.total_tokens)}</td>
                    <td class="num-col mono">${formatNum(item.cache_read_tokens)}</td>
                    <td class="num-col mono">${formatNum(item.thinking_tokens)}</td>
                  </tr>
                `,
              )
              .join('')}
          </tbody>
        </table>
      </div>
    `
    : '<div class="empty-state">近 30 天暂无外部模型调用账本记录</div>';

  const eventsHtml = data.recent_events.length
    ? data.recent_events
        .map((ev) => {
          const st = renderStatusBadge(ev.status);
          const cidShort = (ev.conversation_id || '').slice(0, 8);
          const titleLine =
            ev.previous_title || ev.title
              ? `${ev.previous_title ? esc(ev.previous_title) : '未命名'} → ${ev.title ? esc(ev.title) : '保持不变'}`
              : st.label;
          const detail = ev.reason || ev.message || ev.skip_reason || '';
          return `
            <div class="grouped-row">
              <div class="grouped-info">
                <div class="grouped-title">
                  <span class="badge ${st.cls}">${esc(st.label)}</span>
                  <span>${titleLine}</span>
                </div>
                ${detail ? `<div class="grouped-desc">${esc(detail)}</div>` : ''}
              </div>
              <div class="muted mono" style="font-size:11.5px;">${formatTime(ev.time)} · ${esc(cidShort)}</div>
            </div>
          `;
        })
        .join('')
    : '<div class="empty-state">暂无后台整理事件记录</div>';

  return `
    <div class="stack-lg">
      <div class="kpi-strip">
        <div class="kpi-cell">
          <div class="kpi-value num-lg mono">${formatNum(data.tracked_conversations)}</div>
          <div class="kpi-label">已跟踪会话</div>
          <div class="kpi-sub">本机基线与锁定状态</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-value num-lg mono">${formatNum(attempts)}</div>
          <div class="kpi-label">近 30 天调用</div>
          <div class="kpi-sub">完成 ${formatNum(completed)} 次</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-value num-lg mono">${esc(rate)}</div>
          <div class="kpi-label">调用成功率</div>
          <div class="kpi-sub">失败 ${formatNum(totals.failed)} 次</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-value num-lg mono">${formatNum(totals.total_tokens)}</div>
          <div class="kpi-label">总 Token 消耗</div>
          <div class="kpi-sub">缓存 ${formatNum(totals.cache_read_tokens)} · 思考 ${formatNum(totals.thinking_tokens)}</div>
        </div>
      </div>

      <section class="card card-flush">
        <div class="card-flush-head">
          <div class="card-title">按模型用量统计（近 30 天）</div>
          <span class="card-subtitle">只统计摘要，不留存对话内容</span>
        </div>
        ${byModelHtml}
      </section>

      <section class="card card-flush">
        <div class="card-flush-head">
          <div class="card-title">最近自动整理记录</div>
          <span class="card-subtitle">最多显示 20 条</span>
        </div>
        <div class="grouped-list">${eventsHtml}</div>
      </section>
    </div>
  `;
}

function renderAdvancedTab(data: AppStatePayload): string {
  const cfg = data.config;
  const catHtml = (data.categories || [])
    .map((c) => `<div class="category-pill" title="${esc(c.emoji)} ${esc(c.label)}">${esc(c.emoji)} ${esc(c.label)}</div>`)
    .join('');

  return `
    <div class="stack-lg">
      <div class="row-between">
        <div>
          <div class="card-title" style="font-size:15px;">高级运行参数</div>
          <div class="card-subtitle">调整上下文读取范围、并发槽位与本地存储回退策略</div>
        </div>
        <button type="button" class="btn primary" data-action="save-advanced" ${busy ? 'disabled' : ''}>保存高级设置</button>
      </div>

      <section class="card card-flush">
        <div class="card-flush-head">
          <div class="card-title">上下文与并发控制</div>
        </div>
        <div class="grouped-list">
          <div class="grouped-row">
            <div class="grouped-info">
              <span class="grouped-title">读取最近对话轮次</span>
              <span class="grouped-desc">每次分析标题时最多读取的用户/助手轮数（允许范围 3～10）</span>
            </div>
            <div style="width:110px;">
              <input id="adv-turns" type="number" min="3" max="10" value="${esc(cfg.recent_turns)}" />
            </div>
          </div>

          <div class="grouped-row">
            <div class="grouped-info">
              <span class="grouped-title">上下文字符预算</span>
              <span class="grouped-desc">发送给标题模型的单次上下文最大字符数（允许范围 3000～20000）</span>
            </div>
            <div style="width:120px;">
              <input id="adv-chars" type="number" min="3000" max="20000" step="500" value="${esc(cfg.max_context_chars)}" />
            </div>
          </div>

          <div class="grouped-row">
            <div class="grouped-info">
              <span class="grouped-title">后台并发上限</span>
              <span class="grouped-desc">多窗口同时触发 Stop Hook 时的最大并发命名 worker 数（1～8）</span>
            </div>
            <div style="width:110px;">
              <input id="adv-workers" type="number" min="1" max="8" value="${esc(cfg.max_parallel_workers)}" />
            </div>
          </div>

          <div class="grouped-row">
            <div class="grouped-info">
              <span class="grouped-title">允许写入 annotations/*.pbtxt 回退</span>
              <span class="grouped-desc">后台未注入本地 RPC 环境变量时，原子写入 pbtxt 文件并在下次打开同步</span>
            </div>
            <input id="adv-pbtxt" type="checkbox" ${cfg.allow_pbtxt_fallback ? 'checked' : ''} style="width:17px;height:17px;accent-color:var(--accent);" />
          </div>
        </div>
      </section>

      <section class="card stack-sm">
        <div class="card-title">11 类固定分类速查</div>
        <div class="category-grid">${catHtml}</div>
      </section>

      <section class="card stack-sm">
        <div class="card-title">本机数据目录（0600 权限隔离）</div>
        <div class="muted mono" style="font-size:12px;word-break:break-all;">${esc(data.data_dir)}</div>
      </section>
    </div>
  `;
}

function render(): void {
  if (!connected && !stateData) {
    rootEl.innerHTML = '<div class="app-shell"><div class="card"><div class="muted">正在连接设置面板…</div></div></div>';
    return;
  }
  if (!stateData) {
    rootEl.innerHTML = '<div class="app-shell"><div class="card"><div class="muted">正在读取配置状态…</div></div></div>';
    return;
  }

  const cfg = stateData.config;
  const noticeHtml = statusNotice
    ? `<div class="notice-banner ${statusNotice.kind}" style="margin-top:0;">${esc(statusNotice.text)}</div>`
    : '';

  let bodyHtml = '';
  if (activeTab === 'models') {
    bodyHtml = renderModelsTab(cfg, stateData.provider_templates || []);
  } else if (activeTab === 'activity') {
    bodyHtml = renderActivityTab(stateData);
  } else {
    bodyHtml = renderAdvancedTab(stateData);
  }

  rootEl.innerHTML = `
    <div class="app-shell">
      <header class="top-header">
        <div class="brand-mark">
          ${brandMiniIcon()}
          <span class="brand-title">标题设置</span>
        </div>

        <nav class="segmented" role="tablist" aria-label="stack-agy-title 导航">
          <button type="button" class="seg-btn ${activeTab === 'models' ? 'active' : ''}" data-action="tab" data-tab="models">
            ${iconSliders()}
            模型预设
          </button>
          <button type="button" class="seg-btn ${activeTab === 'activity' ? 'active' : ''}" data-action="tab" data-tab="activity">
            ${iconActivity()}
            记录与用量
          </button>
          <button type="button" class="seg-btn ${activeTab === 'advanced' ? 'active' : ''}" data-action="tab" data-tab="advanced">
            ${iconSettings()}
            高级设置
          </button>
        </nav>

        <div class="row">
          <button type="button" class="btn subtle" data-action="refresh" ${busy ? 'disabled' : ''}>
            ${iconRefresh()}
            刷新
          </button>
          <button
            type="button"
            class="btn ${cfg.enabled ? '' : 'subtle'}"
            role="switch"
            aria-checked="${cfg.enabled ? 'true' : 'false'}"
            data-action="toggle-enabled"
            ${busy ? 'disabled' : ''}
          >
            <span class="status-dot ${cfg.enabled ? 'on' : ''}"></span>
            ${cfg.enabled ? '自动命名：已开启' : '自动命名：已暂停'}
          </button>
        </div>
      </header>

      ${noticeHtml}
      <main>${bodyHtml}</main>
    </div>
  `;
}

async function handleAction(target: HTMLElement): Promise<void> {
  const action = target.dataset.action;
  if (!action || !stateData) return;

  if (action === 'tab') {
    const tab = target.dataset.tab as TabKey;
    if (tab === 'models' || tab === 'activity' || tab === 'advanced') {
      activeTab = tab;
      render();
    }
    return;
  }

  if (action === 'open-create') {
    openCreateEditor();
    return;
  }

  if (action === 'close-editor') {
    editor = null;
    testBanner = null;
    render();
    return;
  }

  if (action === 'edit-profile') {
    const pid = target.dataset.id;
    const found = stateData.config.profiles.find((p) => p.id === pid);
    if (found) openEditEditor(found);
    return;
  }

  if (action === 'ask-delete') {
    confirmDeleteId = target.dataset.id || null;
    render();
    return;
  }

  if (action === 'cancel-delete') {
    confirmDeleteId = null;
    render();
    return;
  }

  if (action === 'toggle-show-key' && editor) {
    syncEditorFromDom();
    editor.show_key = !editor.show_key;
    render();
    return;
  }

  if (action === 'apply-template' && editor) {
    syncEditorFromDom();
    const tplId = target.dataset.tpl;
    const tpl = stateData.provider_templates.find((t) => t.id === tplId);
    if (tpl) {
      editor.provider = tpl.provider;
      if (tpl.base_url) editor.base_url = tpl.base_url;
      if (tpl.model) editor.model = tpl.model;
      editor.use_env_proxy = tpl.use_env_proxy;
      if (editor.mode === 'create' && !editor.name.trim()) {
        editor.name = tpl.label;
      }
      render();
    }
    return;
  }

  if (action === 'refresh') {
    busy = true;
    render();
    try {
      await refreshState();
      showNotice('info', '已刷新最新配置与统计');
    } catch (err) {
      showNotice('err', err instanceof Error ? err.message : '刷新失败');
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'toggle-enabled') {
    const nextVal = !stateData.config.enabled;
    busy = true;
    render();
    try {
      const payload = await callServer<AppStatePayload>('app_set_enabled', { enabled: nextVal });
      applyPayload(payload);
      showNotice('ok', nextVal ? '已开启后台自动命名' : '已暂停后台自动命名');
    } catch (err) {
      showNotice('err', err instanceof Error ? err.message : '操作失败');
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'switch-profile') {
    const pid = target.dataset.id;
    if (!pid) return;
    busy = true;
    testBanner = null;
    render();
    try {
      const payload = await callServer<AppStatePayload>('app_switch_profile', { profileId: pid });
      applyPayload(payload);
      showNotice('ok', `已切换至模型：${payload.config.model}`);
    } catch (err) {
      showNotice('err', err instanceof Error ? err.message : '切换失败');
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'confirm-delete') {
    const pid = target.dataset.id;
    if (!pid) return;
    busy = true;
    render();
    try {
      const payload = await callServer<AppStatePayload>('app_delete_profile', { profileId: pid });
      confirmDeleteId = null;
      if (editor && editor.id === pid) {
        editor = null;
      }
      applyPayload(payload);
      showNotice('ok', '已删除模型预设');
    } catch (err) {
      showNotice('err', err instanceof Error ? err.message : '删除失败');
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'test-active' || action === 'test-profile') {
    const pid = action === 'test-profile' ? target.dataset.id : stateData.config.active_profile;
    if (!pid) return;
    busy = true;
    testBanner = null;
    render();
    try {
      const res = await callServer<{
        ok: boolean;
        model?: string;
        latency_ms?: number;
        thinking_mode?: string;
        thinking_tokens?: number;
        error?: string;
      }>('app_test_connection', { profileId: pid });
      testBanner = {
        target: action === 'test-active' ? 'active' : pid,
        ok: Boolean(res.ok),
        text: formatTestResult(res),
      };
    } catch (err) {
      testBanner = {
        target: action === 'test-active' ? 'active' : pid,
        ok: false,
        text: `测试异常 · ${err instanceof Error ? err.message : '未知错误'}`,
      };
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'test-editor' && editor) {
    syncEditorFromDom();
    busy = true;
    testBanner = null;
    render();
    try {
      const args: Record<string, unknown> = {
        provider: editor.provider.trim(),
        base_url: editor.base_url.trim(),
        model: editor.model.trim(),
        thinking_mode: editor.thinking_mode,
        api_key: editor.api_key.trim(),
        clear_api_key: editor.clear_api_key,
        use_env_proxy: editor.use_env_proxy,
      };
      if (editor.mode === 'edit' && editor.id) {
        args.fallbackProfileId = editor.id;
      }
      const res = await callServer<{
        ok: boolean;
        model?: string;
        latency_ms?: number;
        thinking_mode?: string;
        thinking_tokens?: number;
        error?: string;
      }>('app_test_connection', args);
      testBanner = {
        target: 'editor',
        ok: Boolean(res.ok),
        text: formatTestResult(res),
      };
    } catch (err) {
      testBanner = {
        target: 'editor',
        ok: false,
        text: `测试异常 · ${err instanceof Error ? err.message : '未知错误'}`,
      };
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'save-editor' && editor) {
    syncEditorFromDom();
    const activate = target.dataset.activate === 'true';
    const tempNum = Number(editor.temperature);
    const maxTokensNum = Number.parseInt(editor.max_tokens, 10);
    const timeoutNum = Number.parseInt(editor.model_timeout_seconds, 10);
    if (!editor.model.trim() || !editor.base_url.trim()) {
      showNotice('err', '模型名称和 Base URL 不能为空');
      return;
    }

    busy = true;
    render();
    try {
      const args: Record<string, unknown> = {
        name: editor.name.trim() || editor.model.trim(),
        provider: editor.provider.trim() || 'custom',
        base_url: editor.base_url.trim(),
        model: editor.model.trim(),
        thinking_mode: editor.thinking_mode,
        clear_api_key: editor.clear_api_key,
        temperature: Number.isFinite(tempNum) ? tempNum : 0.2,
        max_tokens: Number.isFinite(maxTokensNum) ? maxTokensNum : 256,
        model_timeout_seconds: Number.isFinite(timeoutNum) ? timeoutNum : 30,
        use_env_proxy: editor.use_env_proxy,
        activate,
      };
      if (editor.mode === 'edit' && editor.id) {
        args.id = editor.id;
      }
      if (editor.api_key.trim()) {
        args.api_key = editor.api_key.trim();
      }
      const payload = await callServer<AppStatePayload & { saved_profile_id?: string }>('app_save_profile', args);
      applyPayload(payload);
      editor = null;
      testBanner = null;
      showNotice('ok', activate ? '已保存并切换为当前模型' : '模型预设已保存');
    } catch (err) {
      showNotice('err', err instanceof Error ? err.message : '保存失败');
    } finally {
      busy = false;
      render();
    }
    return;
  }

  if (action === 'save-advanced') {
    const turns = Number.parseInt((document.getElementById('adv-turns') as HTMLInputElement)?.value || '', 10);
    const chars = Number.parseInt((document.getElementById('adv-chars') as HTMLInputElement)?.value || '', 10);
    const workers = Number.parseInt((document.getElementById('adv-workers') as HTMLInputElement)?.value || '', 10);
    const pbtxt = Boolean((document.getElementById('adv-pbtxt') as HTMLInputElement)?.checked);

    busy = true;
    render();
    try {
      const payload = await callServer<AppStatePayload>('app_save_advanced', {
        recent_turns: turns,
        max_context_chars: chars,
        max_parallel_workers: workers,
        allow_pbtxt_fallback: pbtxt,
      });
      applyPayload(payload);
      showNotice('ok', '高级运行参数已保存');
    } catch (err) {
      showNotice('err', err instanceof Error ? err.message : '保存失败');
    } finally {
      busy = false;
      render();
    }
  }
}

rootEl.addEventListener('click', (event) => {
  const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('[data-action]');
  if (!target) return;
  void handleAction(target);
});

app.ontoolinput = ({ arguments: args }) => {
  const tab = typeof args?.tab === 'string' ? args.tab : '';
  if (tab === 'models' || tab === 'activity' || tab === 'advanced') {
    activeTab = tab;
    if (stateData) render();
  }
};

app.ontoolresult = (result) => {
  const sc = result?.structuredContent as Partial<AppStatePayload> | undefined;
  if (sc && sc.config) {
    applyPayload(sc);
    render();
  }
};

const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
const applySystemTheme = () => applyDocumentTheme(systemTheme.matches ? 'dark' : 'light');

function applyHostContext(ctx?: McpUiHostContext): void {
  if (ctx?.theme) {
    // Keep the system fallback active only until the host provides a theme.
    systemTheme.removeEventListener('change', applySystemTheme);
    applyDocumentTheme(ctx.theme);
  }
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

app.onhostcontextchanged = applyHostContext;
systemTheme.addEventListener('change', applySystemTheme);
applySystemTheme();

async function init(): Promise<void> {
  render();
  try {
    await app.connect();
    connected = true;
    applyHostContext(app.getHostContext());
    if (!stateData) {
      await refreshState();
      render();
    } else {
      render();
    }
  } catch (err) {
    rootEl.innerHTML = `<div class="app-shell"><div class="card"><div style="color:var(--danger);">连接设置面板失败：${esc(
      err instanceof Error ? err.message : '未知错误',
    )}</div></div></div>`;
  }
}

void init();
