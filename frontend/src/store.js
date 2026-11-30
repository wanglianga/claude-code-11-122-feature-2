import { reactive } from 'vue'

export const store = reactive({
  user: JSON.parse(localStorage.getItem('user') || 'null'),
  setUser(user, token) {
    this.user = user
    localStorage.setItem('user', JSON.stringify(user))
    localStorage.setItem('token', token)
  },
  logout() {
    this.user = null
    localStorage.removeItem('user')
    localStorage.removeItem('token')
  },
})
