import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import App from './App.vue'
import router from './router'
import { registerAuthErrorHandler } from './api/client'
import { useAuthStore } from './stores/auth'
import './style.css'

const app = createApp(App)

for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component as any)
}

const pinia = createPinia()
app.use(pinia)
app.use(router)
app.use(ElementPlus)

// DP-120 全局 401/403 引导（Q-D120-C A）：
// 会话类 401 → 清空登录态 + 跳 /login?reason=expired；
// 403 PASSWORD_CHANGE_REQUIRED → 跳 /change-password（首登改密兜底）。
// 凭证类 401（AUTH_INVALID_CREDENTIALS/AUTH_LOCKED）不在此处理，由调用页显示错误。
registerAuthErrorHandler((code) => {
  const auth = useAuthStore(pinia)
  const current = router.currentRoute.value
  if (code === 'PASSWORD_CHANGE_REQUIRED') {
    // 首登会话仍有效，不能清空用户或提示“登录过期”。
    if (auth.user) {
      auth.user = { ...auth.user, must_change_password: true }
    }
    auth.sessionExpired = false
    if (current.path !== '/change-password') {
      router.push('/change-password')
    }
    return
  }
  auth.clear(true)
  if (current.path !== '/login') {
    router.push({
      path: '/login',
      query: { reason: 'expired', redirect: current.fullPath },
    })
  }
})

app.mount('#app')
