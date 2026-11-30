<template>
  <router-view v-if="$route.path === '/login'" />
  <el-container v-else style="height: 100vh">
    <el-aside width="220px" style="background: #1f2d3d">
      <div class="logo">门店洗护管理<br /><small>虚构演示 · 非真实洗护建议</small></div>
      <el-menu :default-active="$route.path" router background-color="#1f2d3d"
               text-color="#cfd8e3" active-text-color="#ffd04b">
        <el-menu-item index="/intake">收衣</el-menu-item>
        <el-menu-item index="/confirm">顾客确认</el-menu-item>
        <el-menu-item index="/parts">可拆部件 · 齐套</el-menu-item>
        <el-menu-item index="/machine">机台与排程</el-menu-item>
        <el-menu-item index="/qc">质检</el-menu-item>
        <el-menu-item index="/pickup">取衣</el-menu-item>
        <el-menu-item index="/orders">订单追踪</el-menu-item>
      </el-menu>
    </el-aside>
    <el-container>
      <el-header class="header">
        <span>{{ $route.meta.title }}</span>
        <span>
          <el-tag size="small" effect="plain">{{ store.user?.name }}（{{ store.user?.role }}）</el-tag>
          <el-button size="small" style="margin-left: 8px" @click="logout">退出</el-button>
        </span>
      </el-header>
      <el-main style="background: #f5f7fa">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import { useRouter } from 'vue-router'
import { store } from './store'

const router = useRouter()
function logout() {
  store.logout()
  router.push('/login')
}
</script>

<style>
body { margin: 0; font-family: 'Helvetica Neue', Arial, 'PingFang SC', 'Microsoft YaHei', sans-serif; }
.logo { color: #fff; padding: 18px 16px; font-size: 17px; line-height: 1.5; }
.logo small { color: #8ea4bd; font-size: 11px; }
.header { display: flex; justify-content: space-between; align-items: center;
  background: #fff; border-bottom: 1px solid #e4e7ed; font-size: 16px; font-weight: 600; }
.el-menu { border-right: none; }
.page-card { margin-bottom: 16px; }
.muted { color: #909399; font-size: 12px; }
</style>
