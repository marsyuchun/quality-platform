import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { isNavigationFailure, NavigationFailureType } from 'vue-router'
import App from './App.vue'
import { router } from './router'
import { useAuth } from './stores/auth'
import 'element-plus/dist/index.css'
import './styles.css'

const app = createApp(App)
app.use(createPinia())
app.use(router)
window.addEventListener('session-expired', () => { useAuth().clear(); router.replace('/login') })
window.addEventListener('password-required', () => { router.replace('/password') })

// Run the initial route guard while the UI library downloads. Mount only after
// redirects have settled, so a protected header never flashes on the login page.
async function mount() {
  const [{ installUi }] = await Promise.all([import('./ui'), router.isReady()])
  installUi(app)
  app.mount('#app')
}
mount().catch(error => {
  const status = document.getElementById('startup')
  if (status && isNavigationFailure(error, NavigationFailureType.aborted)) {
    status.textContent = '暂时无法确认登录状态，请检查网络或稍后重试。'
    const retry = document.createElement('button')
    retry.type = 'button'
    retry.textContent = '重试'
    retry.onclick = () => window.location.reload()
    status.append(retry)
    return
  }
  console.error(error)
  if (status) status.textContent = '页面未能加载，请刷新重试。'
})
