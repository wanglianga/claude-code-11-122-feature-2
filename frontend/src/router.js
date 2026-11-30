import { createRouter, createWebHashHistory } from 'vue-router'

const routes = [
  { path: '/login', component: () => import('./views/Login.vue') },
  { path: '/', redirect: '/intake' },
  { path: '/intake', component: () => import('./views/Intake.vue'), meta: { title: '收衣' } },
  { path: '/confirm', component: () => import('./views/Confirm.vue'), meta: { title: '顾客确认' } },
  { path: '/parts', component: () => import('./views/Parts.vue'), meta: { title: '可拆部件 · 齐套' } },
  { path: '/machine', component: () => import('./views/Machine.vue'), meta: { title: '机台与排程' } },
  { path: '/qc', component: () => import('./views/QC.vue'), meta: { title: '质检' } },
  { path: '/pickup', component: () => import('./views/Pickup.vue'), meta: { title: '取衣' } },
  { path: '/orders', component: () => import('./views/Orders.vue'), meta: { title: '订单追踪' } },
]

const router = createRouter({ history: createWebHashHistory(), routes })

router.beforeEach((to) => {
  if (to.path !== '/login' && !localStorage.getItem('token')) return '/login'
})

export default router
