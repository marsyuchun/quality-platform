import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { installUi } from './ui'
import { useAuth } from './stores/auth'
import './styles.css'

const app = createApp(App)
app.use(createPinia())
installUi(app)
app.use(router)
window.addEventListener('session-expired', () => { useAuth().clear(); router.replace('/login') })
window.addEventListener('password-required', () => { router.replace('/password') })
app.mount('#app')
