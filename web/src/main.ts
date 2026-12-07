import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

type TabKey = 'models' | 'activity' | 'advanced';

interface ProfileItem {
  id: string;
  name: string;
  provider: string;
  base_url: string;
  model: string;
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

const rootEl = document.getElementById('app') as HTMLElement;
const app = new App({ name: 'stack-agy-title', version: '0.2.0' }, {});

let connected = false;
let busy = false;
let activeTab: TabKey = 'models';
let stateData: AppStatePayload | null = null;
let editor: EditorDraft | null = null;
let confirmDeleteId: string | null = null;
let toast: { kind: 'success' | 'error' | 'info'; text: string } | null = null;
let testBanner: TestBannerState | null = null;
let toastTimer: number | null = null;

function esc(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function showToast(kind: 'success' | 'error' | 'info', text: string): void {
  toast = { kind, text };
  if (toastTimer !== null) {
    window.clearTimeout(toastTimer);
  }
  toastTimer = window.setTimeout(() => {
    toast = null;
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
  try {
    const payload = await callServer<AppStatePayload>('app_get_state', {});
    applyPayload(payload);
    render();
  } catch (err) {
    showToast('error', err instanceof Error ? err.message : '读取状态失败');
  }
}

function formatTime(epochSec?: number): string {
  if (!epochSec) return '—';
  try {
    const dt = new Date(epochSec * 1000);
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  } catch {
    return String(epochSec);
  }
}

function formatNum(value?: number): string {
  return Number(value || 0).toLocaleString('zh-CN');
}

function renderStatusLabel(status?: string): { cls: string; label: string } {
  switch (status) {
    case 'renamed':
      return { cls: 'ok', label: '已重命名' };
    case 'kept':
      return { cls: 'active', label: '保持原标题' };
    case 'locked':
    case 'manual_title':
      return { cls: 'warn', label: '已锁定/保护' };
    case 'unconfigured_api_key':
      return { cls: 'warn', label: '未配置 Key' };
    case 'error':
      return { cls: 'err', label: '执行出错' };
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
  const val = (id: string) => (document.getElementById(id) as HTMLInputElement | null)?.value ?? '';
  const checked = (id: string) => Boolean((document.getElementById(id) as HTMLInputElement | null)?.checked);
  editor.name = val('ed-name');
  editor.provider = val('ed-provider');
  editor.model = val('ed-model');
  editor.base_url = val('ed-base-url');
  editor.api_key = val('ed-api-key');
  editor.temperature = val('ed-temp');
  editor.max_tokens = val('ed-max-tokens');
  editor.model_timeout_seconds = val('ed-timeout');
  editor.use_env_proxy = checked('ed-proxy');
  editor.clear_api_key = checked('ed-clear-key');
}

function renderModelsTab(cfg: AppConfig, templates: ProviderTemplate[]): string {
  const activeProfile = cfg.profiles.find((p) => p.id === cfg.active_profile) || cfg.profiles[0];
  const keyBadge = cfg.api_key_configured
    ? `<span class="badge ok">已配置密钥 ${esc(cfg.api_key_masked || '')}${cfg.api_key_source === 'env' ? ' (环境变量)' : ''}</span>`
    : '<span class="badge warn">未配置 API Key</span>';

  const activeBanner =
    testBanner && testBanner.target === 'active'
      ? `<div class="test-banner ${testBanner.ok ? 'ok' : 'err'}">${esc(testBanner.text)}</div>`
      : '';

  const profilesHtml = cfg.profiles
    .map((p) => {
      const itemBanner =
        testBanner && testBanner.target === p.id
          ? `<div class="test-banner ${testBanner.ok ? 'ok' : 'err'}">${esc(testBanner.text)}</div>`
          : '';
      const deleteControls =
        confirmDeleteId === p.id
          ? `
            <button class="btn sm danger" data-action="confirm-delete" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>确认删除</button>
            <button class="btn sm" data-action="cancel-delete" ${busy ? 'disabled' : ''}>取消</button>
          `
          : `
            <button class="btn sm" data-action="ask-delete" data-id="${esc(p.id)}" ${busy || cfg.profiles.length <= 1 ? 'disabled' : ''}>删除</button>
          `;

      return `
        <div class="profile-item ${p.is_active ? 'active' : ''}">
          <div class="profile-top">
            <div class="active-info">
              <div class="profile-title-row">
                <span class="profile-name">${esc(p.name)}</span>
                ${p.is_active ? '<span class="badge active">当前生效</span>' : ''}
                <span class="badge">${esc(p.provider)}</span>
              </div>
              <div class="meta-line mono">${esc(p.model)} · ${esc(p.base_url)}</div>
              <div class="meta-line">密钥：${p.api_key_configured ? esc(p.api_key_masked || '已配置') : '未配置'} · 代理：${p.use_env_proxy ? '遵循环境' : '直连'}</div>
            </div>
          </div>
          <div class="profile-actions">
            ${p.is_active ? '' : `<button class="btn sm primary" data-action="switch-profile" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>设为当前</button>`}
            <button class="btn sm" data-action="test-profile" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>测试</button>
            <button class="btn sm" data-action="edit-profile" data-id="${esc(p.id)}" ${busy ? 'disabled' : ''}>编辑</button>
            ${deleteControls}
          </div>
          ${itemBanner}
        </div>
      `;
    })
    .join('');

  let editorHtml = '';
  if (editor) {
    const edBanner =
      testBanner && testBanner.target === 'editor'
        ? `<div class="test-banner ${testBanner.ok ? 'ok' : 'err'}">${esc(testBanner.text)}</div>`
        : '';
    const chipsHtml = templates
      .map(
        (tpl) =>
          `<button type="button" class="chip-btn" data-action="apply-template" data-tpl="${esc(tpl.id)}">${esc(tpl.label)}</button>`,
      )
      .join('');
    const keyPlaceholder = editor.has_existing_key
      ? `留空保留当前密钥 (${editor.existing_key_masked || '已配置'})`
      : '输入接口 API Key（本地 Ollama 可留空）';

    editorHtml = `
      <div class="editor-card" id="editor-card">
        <div class="section-header">
          <h3 class="section-title">${editor.mode === 'create' ? '新增模型预设' : `编辑预设：${esc(editor.name)}`}</h3>
          <button type="button" class="btn sm" data-action="close-editor">收起</button>
        </div>
        <div class="template-chips">${chipsHtml}</div>
        <div class="form-grid">
          <div class="field">
            <label for="ed-name">预设名称</label>
            <input id="ed-name" class="input" type="text" value="${esc(editor.name)}" placeholder="例如：DeepSeek 官方 / 公司网关" />
          </div>
          <div class="field">
            <label for="ed-model">模型名称 (Model)</label>
            <input id="ed-model" class="input mono" type="text" value="${esc(editor.model)}" placeholder="deepseek-chat" />
          </div>
        </div>
        <div class="field">
          <label for="ed-base-url">接口地址 (Base URL)</label>
          <input id="ed-base-url" class="input mono" type="text" value="${esc(editor.base_url)}" placeholder="https://api.deepseek.com" />
        </div>
        <div class="field">
          <label for="ed-api-key">API Key（仅存本机 0600 文件，不传给对话模型）</label>
          <div class="input-row">
            <input id="ed-api-key" class="input mono" type="${editor.show_key ? 'text' : 'password'}" value="${esc(editor.api_key)}" placeholder="${esc(keyPlaceholder)}" />
            <button type="button" class="btn sm" data-action="toggle-show-key">${editor.show_key ? '隐藏' : '显示'}</button>
          </div>
          ${
            editor.has_existing_key
              ? `<label class="checkbox-row"><input id="ed-clear-key" type="checkbox" ${editor.clear_api_key ? 'checked' : ''} /> 清空该预设已保存的 API Key</label>`
              : '<input id="ed-clear-key" type="checkbox" style="display:none" />'
          }
        </div>
        <div class="form-grid">
          <div class="field">
            <label for="ed-provider">服务商标识 (Provider)</label>
            <input id="ed-provider" class="input mono" type="text" value="${esc(editor.provider)}" placeholder="deepseek" />
          </div>
          <div class="field">
            <label for="ed-temp">Temperature (0.0～1.5)</label>
            <input id="ed-temp" class="input" type="number" step="0.1" min="0" max="1.5" value="${esc(editor.temperature)}" />
          </div>
          <div class="field">
            <label for="ed-max-tokens">Max Tokens (64～1024)</label>
            <input id="ed-max-tokens" class="input" type="number" min="64" max="1024" value="${esc(editor.max_tokens)}" />
          </div>
          <div class="field">
            <label for="ed-timeout">请求超时秒数 (10～180)</label>
            <input id="ed-timeout" class="input" type="number" min="10" max="180" value="${esc(editor.model_timeout_seconds)}" />
          </div>
        </div>
        <label class="checkbox-row">
          <input id="ed-proxy" type="checkbox" ${editor.use_env_proxy ? 'checked' : ''} />
          遵循系统环境代理变量（HTTPS_PROXY / HTTP_PROXY）
        </label>
        ${edBanner}
        <div class="form-footer">
          <button type="button" class="btn" data-action="test-editor" ${busy ? 'disabled' : ''}>测试此配置</button>
          <button type="button" class="btn" data-action="save-editor" data-activate="false" ${busy ? 'disabled' : ''}>保存</button>
          <button type="button" class="btn primary" data-action="save-editor" data-activate="true" ${busy ? 'disabled' : ''}>保存并切换</button>
        </div>
      </div>
    `;
  }

  return `
    <div class="card highlight">
      <div class="section-header">
        <h3 class="section-title">当前生效模型</h3>
        <button class="btn sm primary" data-action="test-active" ${busy ? 'disabled' : ''}>测试连通性</button>
      </div>
      <div class="active-main">
        <div class="active-info">
          <div class="model-name">${esc(activeProfile?.name || '默认配置')} · <span class="mono">${esc(cfg.model)}</span></div>
          <div class="meta-line mono">${esc(cfg.base_url)}</div>
          <div class="badge-row">
            ${keyBadge}
            <span class="badge">${cfg.enabled ? '自动整理已开启' : '自动整理已暂停'}</span>
            <span class="badge">超时 ${esc(cfg.model_timeout_seconds)}s</span>
          </div>
        </div>
      </div>
      ${activeBanner}
    </div>

    <div class="card">
      <div class="section-header">
        <h3 class="section-title">多模型预设 (${cfg.profiles.length})</h3>
        <button class="btn sm primary" data-action="open-create" ${busy ? 'disabled' : ''}>+ 新增预设</button>
      </div>
      <div class="profile-list">${profilesHtml}</div>
    </div>
    ${editorHtml}
  `;
}

function renderActivityTab(data: AppStatePayload): string {
  const totals = data.usage?.totals || {};
  const attempts = Number(totals.attempts || 0);
  const completed = Number(totals.completed || 0);
  const rate = attempts > 0 ? `${Math.round((completed / attempts) * 100)}%` : '—';

  const byModelEntries = Object.entries(data.usage?.by_model || {});
  const byModelHtml = byModelEntries.length
    ? byModelEntries
        .map(
          ([key, item]) => `
            <div class="event-item">
              <div class="event-head">
                <span class="mono" style="font-weight:600;">${esc(key)}</span>
                <span class="badge">${formatNum(item.completed)} / ${formatNum(item.attempts)} 次成功</span>
              </div>
              <div class="event-meta">总 Token：${formatNum(item.total_tokens)}（输入 ${formatNum(item.input_tokens)} · 缓存命中 ${formatNum(item.cache_read_tokens)} · 输出 ${formatNum(item.output_tokens)}）</div>
            </div>
          `,
        )
        .join('')
    : '<div class="empty-state">近 30 天暂无外部模型调用账本记录</div>';

  const eventsHtml = data.recent_events.length
    ? data.recent_events
        .map((ev) => {
          const st = renderStatusLabel(ev.status);
          const cidShort = (ev.conversation_id || '').slice(0, 8);
          const titleLine =
            ev.previous_title || ev.title
              ? `${ev.previous_title ? esc(ev.previous_title) : '未命名'} → ${ev.title ? esc(ev.title) : '保持不变'}`
              : st.label;
          const detail = ev.reason || ev.message || ev.skip_reason || '';
          return `
            <div class="event-item">
              <div class="event-head">
                <span class="badge ${st.cls}">${esc(st.label)}</span>
                <span class="meta-line">${formatTime(ev.time)} · <span class="mono">${esc(cidShort)}</span></span>
              </div>
              <div class="event-titles">${titleLine}</div>
              ${detail ? `<div class="event-meta">${esc(detail)}</div>` : ''}
            </div>
          `;
        })
        .join('')
    : '<div class="empty-state">暂无后台整理事件记录</div>';

  return `
    <div class="stat-grid">
      <div class="stat-card">
        <div class="stat-label">已跟踪会话</div>
        <div class="stat-val">${formatNum(data.tracked_conversations)}</div>
        <div class="stat-sub">本机基线与锁定状态</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">近 30 天调用</div>
        <div class="stat-val">${formatNum(attempts)}</div>
        <div class="stat-sub">成功率 ${rate}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">总 Token 消耗</div>
        <div class="stat-val">${formatNum(totals.total_tokens)}</div>
        <div class="stat-sub">缓存命中 ${formatNum(totals.cache_read_tokens)}</div>
      </div>
    </div>

    <div class="card">
      <div class="section-header">
        <h3 class="section-title">按模型用量拆分（近 30 天）</h3>
        <button class="btn sm" data-action="refresh" ${busy ? 'disabled' : ''}>刷新</button>
      </div>
      <div class="event-list">${byModelHtml}</div>
    </div>

    <div class="card">
      <div class="section-header">
        <h3 class="section-title">最近自动整理记录</h3>
        <span class="meta-line">最多显示 20 条</span>
      </div>
      <div class="event-list">${eventsHtml}</div>
    </div>
  `;
}

function renderAdvancedTab(data: AppStatePayload): string {
  const cfg = data.config;
  const catHtml = (data.categories || [])
    .map((c) => `<div class="category-pill" title="${esc(c.emoji)} ${esc(c.label)}">${esc(c.emoji)} ${esc(c.label)}</div>`)
    .join('');

  return `
    <div class="card">
      <div class="section-header">
        <h3 class="section-title">后台运行与并发参数</h3>
      </div>
      <div class="form-grid">
        <div class="field">
          <label for="adv-turns">读取最近轮次 (3～10)</label>
          <input id="adv-turns" class="input" type="number" min="3" max="10" value="${esc(cfg.recent_turns)}" />
        </div>
        <div class="field">
          <label for="adv-chars">上下文字符预算 (3000～20000)</label>
          <input id="adv-chars" class="input" type="number" min="3000" max="20000" step="500" value="${esc(cfg.max_context_chars)}" />
        </div>
        <div class="field">
          <label for="adv-workers">后台并发上限 (1～8)</label>
          <input id="adv-workers" class="input" type="number" min="1" max="8" value="${esc(cfg.max_parallel_workers)}" />
        </div>
      </div>
      <label class="checkbox-row">
        <input id="adv-pbtxt" type="checkbox" ${cfg.allow_pbtxt_fallback ? 'checked' : ''} />
        无本地服务变量时允许原子写入 annotations/*.pbtxt 回退同步
      </label>
      <div class="form-footer">
        <button class="btn primary" data-action="save-advanced" ${busy ? 'disabled' : ''}>保存高级设置</button>
      </div>
    </div>

    <div class="card">
      <div class="section-header">
        <h3 class="section-title">11 类规范分类速查</h3>
      </div>
      <div class="category-grid">${catHtml}</div>
    </div>

    <div class="card">
      <div class="section-header">
        <h3 class="section-title">本机运行数据目录 (0600 权限隔离)</h3>
      </div>
      <div class="meta-line mono">${esc(data.data_dir)}</div>
    </div>
  `;
}

function render(): void {
  if (!connected && !stateData) {
    rootEl.innerHTML = '<div class="loading-box">正在连接 stack-agy-title 设置面板…</div>';
    return;
  }
  if (!stateData) {
    rootEl.innerHTML = '<div class="loading-box">正在读取配置状态…</div>';
    return;
  }

  const cfg = stateData.config;
  const toastHtml = toast
    ? `<div class="toast ${toast.kind}"><span>${esc(toast.text)}</span></div>`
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
    <header class="header-bar">
      <div class="brand-wrap">
        <div class="brand-icon">T</div>
        <div>
          <div class="brand-title">stack-agy-title</div>
          <div class="brand-sub">标题自动整理与多模型预设</div>
        </div>
      </div>
      <div class="hook-toggle-box">
        <span class="hook-toggle-label">后台自动命名</span>
        <button
          type="button"
          class="switch-btn"
          role="switch"
          aria-checked="${cfg.enabled ? 'true' : 'false'}"
          aria-label="切换后台自动命名"
          data-action="toggle-enabled"
          ${busy ? 'disabled' : ''}
        ></button>
      </div>
    </header>

    <nav class="tabs" role="tablist">
      <button type="button" class="tab-btn ${activeTab === 'models' ? 'active' : ''}" data-action="tab" data-tab="models">模型预设</button>
      <button type="button" class="tab-btn ${activeTab === 'activity' ? 'active' : ''}" data-action="tab" data-tab="activity">记录与用量</button>
      <button type="button" class="tab-btn ${activeTab === 'advanced' ? 'active' : ''}" data-action="tab" data-tab="advanced">高级设置</button>
    </nav>

    ${toastHtml}
    ${bodyHtml}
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
      showToast('info', '已刷新最新状态');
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
      showToast('success', nextVal ? '已开启后台自动命名' : '已暂停后台自动命名');
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : '操作失败');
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
      showToast('success', `已切换至模型预设：${payload.config.model}`);
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : '切换失败');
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
      showToast('success', '已删除模型预设');
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : '删除失败');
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
      const res = await callServer<{ ok: boolean; model?: string; latency_ms?: number; error?: string }>(
        'app_test_connection',
        { profileId: pid },
      );
      testBanner = {
        target: action === 'test-active' ? 'active' : pid,
        ok: Boolean(res.ok),
        text: res.ok
          ? `连通成功 · 模型 ${res.model || ''} · 延迟 ${res.latency_ms ?? 0} ms`
          : `连通失败 · ${res.error || '未知错误'}`,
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
        api_key: editor.api_key.trim(),
        clear_api_key: editor.clear_api_key,
        use_env_proxy: editor.use_env_proxy,
      };
      if (editor.mode === 'edit' && editor.id) {
        args.fallbackProfileId = editor.id;
      }
      const res = await callServer<{ ok: boolean; model?: string; latency_ms?: number; error?: string }>(
        'app_test_connection',
        args,
      );
      testBanner = {
        target: 'editor',
        ok: Boolean(res.ok),
        text: res.ok
          ? `连通成功 · 模型 ${res.model || ''} · 延迟 ${res.latency_ms ?? 0} ms`
          : `连通失败 · ${res.error || '未知错误'}`,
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
      showToast('error', '模型名称和 Base URL 不能为空');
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
      showToast('success', activate ? '已保存并切换为当前模型' : '模型预设已保存');
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : '保存失败');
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
      showToast('success', '高级运行参数已保存');
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : '保存失败');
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

app.onhostcontextchanged = (ctx) => {
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init(): Promise<void> {
  render();
  try {
    await app.connect();
    connected = true;
    const ctx = app.getHostContext();
    if (ctx?.theme) applyDocumentTheme(ctx.theme);
    if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    if (!stateData) {
      await refreshState();
    } else {
      render();
    }
  } catch (err) {
    rootEl.innerHTML = `<div class="loading-box" style="color:var(--text-danger);">连接设置面板失败：${esc(
      err instanceof Error ? err.message : '未知错误',
    )}</div>`;
  }
}

void init();
