import { createRouter, createWebHashHistory, type RouteLocationNormalized } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    {
      path: '/',
      redirect: '/datasets',
    },
    {
      path: '/login',
      name: 'Login',
      component: () => import('../views/LoginView.vue'),
    },
    {
      path: '/change-password',
      name: 'ChangePassword',
      component: () => import('../views/ChangePasswordView.vue'),
    },
    {
      path: '/account/password',
      name: 'AccountPassword',
      component: () => import('../views/ChangePasswordView.vue'),
    },
    {
      path: '/datasets',
      name: 'Datasets',
      component: () => import('../views/DatasetView.vue'),
    },
    {
      path: '/datasets/:datasetId',
      name: 'DatasetDetail',
      component: () => import('../views/DatasetDetail.vue'),
      props: true,
    },
    {
      path: '/metrics',
      name: 'Metrics',
      component: () => import('../views/MetricsView.vue'),
    },
    {
      path: '/analysis',
      name: 'Analysis',
      component: () => import('../views/AnalysisView.vue'),
    },
    {
      path: '/runs',
      name: 'RunHistory',
      component: () => import('../views/RunHistoryView.vue'),
    },
    {
      path: '/reports',
      name: 'Reports',
      component: () => import('../views/ReportView.vue'),
    },
    {
      path: '/eval',
      name: 'Evaluation',
      component: () => import('../views/EvaluationView.vue'),
    },
    {
      path: '/users',
      name: 'Users',
      component: () => import('../views/UserManagementView.vue'),
    },
    {
      path: '/audit',
      name: 'Audit',
      component: () => import('../views/AuditLogView.vue'),
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'NotFound',
      component: () => import('../views/NotFoundView.vue'),
    },
  ],
})

/** 只接受站内路径作为登录后回跳目标，防开放重定向 */
function safeRedirect(to: RouteLocationNormalized): string {
  const r = to.query?.redirect
  return typeof r === 'string' && r.startsWith('/') ? r : '/datasets'
}

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  // 应用启动时恢复一次会话（/auth/me），已恢复则跳过
  if (!auth.initialized) {
    await auth.fetchMe()
  }
  const loggedIn = !!auth.user
  const mustChange = !!auth.user?.must_change_password

  if (to.path === '/login') {
    // 已登录且无需改密 → 不留在登录页
    if (loggedIn && !mustChange) return safeRedirect(to)
    return true
  }
  if (to.path === '/change-password') {
    if (!loggedIn) return { path: '/login', query: { redirect: to.fullPath } }
    // 已改密 → 不留首登强制改密页；主动改密请走 /account/password。
    if (!mustChange) return { path: '/account/password' }
    return true
  }
  if (to.path === '/account/password') {
    if (!loggedIn) return { path: '/login', query: { redirect: to.fullPath } }
    // 首登未改密不能借普通入口绕过强制流程。
    if (mustChange) return { path: '/change-password' }
    return true
  }
  // 业务页：未登录 → 登录页（带回跳）；首登未改密 → 强制改密页（UX-T42 不可跳过）
  if (!loggedIn) {
    // 会话类 401 刚被拦截器置位 → 带 reason=expired 提示（与拦截器跳转竞争时守卫胜出也不丢提示）
    if (auth.sessionExpired) {
      return { path: '/login', query: { reason: 'expired', redirect: to.fullPath } }
    }
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (mustChange) return { path: '/change-password' }
  // /eval 由页面显示就地无权限状态且不请求数据；API 403 仍是最终权限边界。
  return true
})

export default router
