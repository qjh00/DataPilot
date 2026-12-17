<script setup lang="ts">
import { RouterView, useRouter, useRoute } from 'vue-router'
import { computed } from 'vue'
import { useAuthStore } from './stores/auth'
import { useSessionStore } from './stores/session'
import { useRunStore } from './stores/run'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const sessionStore = useSessionStore()
const runStore = useRunStore()

// 未登录或处于登录/改密页时不渲染工作台导航（UX-T40 登录前无业务入口）
const showNav = computed(
  () =>
    !!auth.user &&
    route.path !== '/login' &&
    route.path !== '/change-password' && route.path !== '/account/password',
)

const roleLabel = computed(() => {
  const map: Record<string, string> = {
    admin: '管理员',
    analyst: '分析师',
    viewer: '只读用户',
  }
  return map[auth.user?.role ?? ''] ?? auth.user?.role ?? ''
})

function goChangePassword() {
  router.push('/account/password')
}

async function onLogout() {
  await auth.logout()
  sessionStore.clearIdentity()
  runStore.reset()
  router.push('/login')
}

const activeTab = computed(() =>
  route.path === '/users' || route.path === '/audit'
    ? ''
    : route.path.startsWith('/analysis')
    ? 'analysis'
    : route.path.startsWith('/runs')
      ? 'runs'
      : route.path.startsWith('/reports')
        ? 'reports'
        : route.path.startsWith('/eval')
          ? 'eval'
          : route.path.startsWith('/metrics')
            ? 'metrics'
            : route.path.startsWith('/datasets/') &&
                !route.path.endsWith('/datasets')
              ? 'dataset-detail'
              : 'datasets',
)

function goDatasets() {
  router.push('/datasets')
}
function goMetrics() {
  router.push('/metrics')
}
function goAnalysis() {
  router.push('/analysis')
}
function goRuns() {
  router.push('/runs')
}
function goReports() {
  router.push('/reports')
}
function goEval() {
  router.push('/eval')
}

function focusMain() {
  document.getElementById('main-content')?.focus()
}
</script>

<template>
  <div class="app-root">
    <a class="skip-link" href="#main-content" @click.prevent="focusMain">跳到主要内容</a>
    <header class="app-header" :class="{ 'with-nav': showNav }">
      <div class="brand">
        <strong>DataPilot</strong>
        <span class="badge">团队版</span>
      </div>
      <nav v-if="showNav" class="tabs" aria-label="主导航">
        <button
          :class="[
            'tab',
            { active: activeTab === 'datasets' || activeTab === 'dataset-detail' },
          ]"
          :aria-current="activeTab === 'datasets' || activeTab === 'dataset-detail' ? 'page' : undefined"
          @click="goDatasets"
        >
          数据集
        </button>
        <button
          :class="['tab', { active: activeTab === 'metrics' }]"
          :aria-current="activeTab === 'metrics' ? 'page' : undefined"
          @click="goMetrics"
        >
          指标管理
        </button>
        <button
          :class="['tab', { active: activeTab === 'analysis' }]"
          :aria-current="activeTab === 'analysis' ? 'page' : undefined"
          @click="goAnalysis"
        >
          分析会话
        </button>
        <button
          :class="['tab', { active: activeTab === 'runs' }]"
          :aria-current="activeTab === 'runs' ? 'page' : undefined"
          @click="goRuns"
        >
          执行记录
        </button>
        <button
          :class="['tab', { active: activeTab === 'reports' }]"
          :aria-current="activeTab === 'reports' ? 'page' : undefined"
          @click="goReports"
        >
          周报/月报
        </button>
        <button
          v-if="auth.user?.role === 'admin'"
          :class="['tab', { active: activeTab === 'eval' }]"
          :aria-current="activeTab === 'eval' ? 'page' : undefined"
          @click="goEval"
        >
          评估
        </button>
      </nav>
      <div v-if="showNav" class="hint">
        只读分析 · 已声明关联可在会话中选择 · 结果最多展示 500 行
      </div>
      <div v-if="auth.user" class="user-menu">
        <el-dropdown trigger="click">
          <button type="button" class="user-trigger" aria-label="打开账号与管理菜单">
            <el-icon><User /></el-icon>
            {{ auth.user.username }}
            <el-tag size="small" type="info" effect="plain">{{
              roleLabel
            }}</el-tag>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item
                v-if="auth.user?.role === 'admin'"
                @click="router.push('/users')"
                >账号管理</el-dropdown-item
              >
              <el-dropdown-item
                v-if="auth.user?.role === 'admin'"
                @click="router.push('/audit')"
                >审计日志</el-dropdown-item
              >
              <el-dropdown-item @click="goChangePassword"
                >修改我的口令</el-dropdown-item
              >
              <el-dropdown-item divided @click="onLogout"
                >退出登录</el-dropdown-item
              >
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <main id="main-content" class="app-main" tabindex="-1">
      <RouterView />
    </main>

    <footer class="app-footer">
      DataPilot 团队版 · 结果请核对指标口径
    </footer>
  </div>
</template>

<style>
/* reset */
* {
  box-sizing: border-box;
}
body {
  margin: 0;
  font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  background: #fafafa;
  color: #303133;
}
#app {
  min-height: 100vh;
}
.app-root {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.skip-link {
  position: fixed;
  top: 8px;
  left: 8px;
  z-index: 100;
  padding: 8px 12px;
  background: #409eff;
  color: #fff;
  border-radius: 4px;
  transform: translateY(-160%);
}
.skip-link:focus {
  transform: translateY(0);
}
.app-main:focus {
  outline: none;
}
/* 窄屏保护：仅在视口小于既定弹窗/抽屉宽度时生效，桌面仍使用原尺寸。 */
.el-dialog {
  max-width: calc(100vw - 32px);
}
.el-drawer {
  max-width: 100vw;
}
.tab:focus-visible,
.user-trigger:focus-visible {
  outline: 2px solid #409eff;
  outline-offset: 2px;
}

.app-header {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 12px 24px;
  background: #fff;
  border-bottom: 1px solid #ebeef5;
  position: sticky;
  top: 0;
  z-index: 10;
}
.brand {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex: 0 0 auto;
}
.brand strong {
  font-size: 18px;
  color: #1f2d3d;
}
.badge {
  font-size: 12px;
  color: #909399;
  background: #f4f4f5;
  padding: 2px 8px;
  border-radius: 10px;
}
.tabs {
  display: flex;
  flex: 0 0 auto;
  gap: 4px;
  min-width: 0;
}
.tab {
  flex: 0 0 auto;
  white-space: nowrap;
  padding: 6px 16px;
  border: none;
  background: transparent;
  cursor: pointer;
  font-size: 14px;
  color: #606266;
  border-bottom: 2px solid transparent;
  transition: all 0.2s;
}
.tab:hover {
  color: #409eff;
}
.tab.active {
  color: #409eff;
  border-bottom-color: #409eff;
  font-weight: 600;
}
.app-header .hint {
  margin-left: auto;
  font-size: 12px;
  color: #909399;
}
.user-menu {
  margin-left: auto;
}
.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  font-size: 14px;
  font-family: inherit;
  color: #606266;
  background: transparent;
  border: 0;
  padding: 4px;
  outline: none;
}
.user-trigger:hover {
  color: #409eff;
}

.app-main {
  flex: 1;
  padding: 24px;
  max-width: 1280px;
  width: 100%;
  margin: 0 auto;
}

.app-footer {
  text-align: center;
  padding: 12px;
  font-size: 12px;
  color: #c0c4cc;
  border-top: 1px solid #ebeef5;
}

/* DP-127：窄屏导航换行 + 吸顶头部过高会遮挡内容。
   手机/窄窗口改为两行自然文档流：第一行品牌与账号，第二行可横向滚动导航。 */
@media (max-width: 1240px) {
  .app-header {
    position: static;
    flex-wrap: wrap;
    gap: 10px 16px;
    padding: 10px 16px;
  }
  .app-header.with-nav {
    padding-bottom: 0;
  }
  .brand {
    order: 1;
  }
  .user-menu {
    order: 2;
    margin-left: auto;
  }
  .app-header .hint {
    display: none;
  }
  .tabs {
    order: 3;
    flex-basis: 100%;
    width: 100%;
    max-width: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: thin;
  }
  .tab {
    padding: 8px 12px;
  }
  .app-main {
    padding: 16px;
  }
  .app-footer {
    padding: 12px 16px;
  }
}

@media (max-width: 480px) {
  .brand .badge {
    display: none;
  }
  .user-trigger {
    font-size: 12px;
  }
  .user-trigger .el-tag {
    display: none;
  }
  .app-main {
    padding: 12px;
  }
}
</style>
