<template>
  <div class="login-wrap">
    <el-card class="login-card">
      <h2>门店洗护管理系统</h2>
      <p class="muted">虚构织物 / 程序 / 设备规则的本地模拟演示，不构成真实化学处理建议</p>
      <el-form @submit.prevent="doLogin">
        <el-form-item>
          <el-input v-model="username" placeholder="用户名" autofocus />
        </el-form-item>
        <el-form-item>
          <el-input v-model="password" type="password" placeholder="密码" show-password />
        </el-form-item>
        <el-button type="primary" style="width: 100%" :loading="loading" @click="doLogin">登录</el-button>
      </el-form>
      <el-divider />
      <div class="muted">
        测试账号：admin/admin123（店长）· intake/intake123（收衣）· operator/operator123（机台）·
        qc/qc123（质检）· clerk/clerk123（取衣）
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import api from '../api'
import { store } from '../store'

const username = ref('admin')
const password = ref('admin123')
const loading = ref(false)
const router = useRouter()

async function doLogin() {
  loading.value = true
  try {
    const { data } = await api.post('/auth/login', { username: username.value, password: password.value })
    store.setUser(data.user, data.token)
    ElMessage.success(`欢迎，${data.user.name}`)
    router.push('/intake')
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-wrap { height: 100vh; display: flex; align-items: center; justify-content: center; background: #eef2f7; }
.login-card { width: 420px; }
h2 { margin: 0 0 4px; }
</style>
