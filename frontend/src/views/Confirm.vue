<template>
  <div>
    <el-alert type="info" class="page-card" :closable="false"
              title="此处登记顾客当面确认：程序批准、数量变更、程序变更、质检决定。所有确认均记录顾客姓名与时间，批准后不可直接改动。" />

    <el-card class="page-card">
      <template #header>待顾客批准的程序（{{ pendingApprovals.length }}）</template>
      <el-table :data="pendingApprovals" size="small">
        <el-table-column prop="tag" label="标签" width="110" />
        <el-table-column prop="description" label="描述" width="110" />
        <el-table-column prop="order_code" label="订单" width="100" />
        <el-table-column label="建议程序" width="140">
          <template #default="{ row }">{{ row.proposed_program?.name || '未选择' }}</template>
        </el-table-column>
        <el-table-column prop="damage_notes" label="原有破损" show-overflow-tooltip />
        <el-table-column prop="stain_estimate" label="污渍预估（非保证）" show-overflow-tooltip />
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button size="small" type="success" :disabled="!row.proposed_program"
                       @click="approve(row)">顾客批准</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="page-card">
      <template #header>待确认的数量变更（新增件/撤件）（{{ changes.length }}）</template>
      <el-table :data="changes" size="small">
        <el-table-column prop="id" label="#" width="60" />
        <el-table-column prop="order_code" label="订单" width="100" />
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.type === 'ADD' ? 'primary' : 'warning'">
              {{ row.type === 'ADD' ? '新增件' : '撤件' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="内容">
          <template #default="{ row }">
            <span v-if="row.type === 'ADD'">
              {{ row.payload.garments.map((g) => `${g.tag}(${g.description || '未描述'})`).join('、') }}
            </span>
            <span v-else>{{ row.payload.garments.map((g) => g.tag).join('、') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_by" label="发起人" width="100" />
        <el-table-column label="操作" width="180">
          <template #default="{ row }">
            <el-button size="small" type="success" @click="confirmChange(row, true)">顾客确认</el-button>
            <el-button size="small" type="danger" @click="confirmChange(row, false)">拒绝</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="page-card">
      <template #header>待确认的程序变更（批准后改动须重新确认）（{{ programChanges.length }}）</template>
      <el-table :data="programChanges" size="small">
        <el-table-column prop="tag" label="标签" width="110" />
        <el-table-column label="变更" width="200">
          <template #default="{ row }">{{ row.old_program }} → {{ row.new_program }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" />
        <el-table-column prop="created_by" label="发起人" width="100" />
        <el-table-column label="操作" width="180">
          <template #default="{ row }">
            <el-button size="small" type="success" @click="confirmProgramChange(row, true)">顾客确认</el-button>
            <el-button size="small" type="danger" @click="confirmProgramChange(row, false)">拒绝</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="page-card">
      <template #header>质检存疑 · 待顾客决定（{{ pendingCustomer.length }}）</template>
      <el-table :data="pendingCustomer" size="small">
        <el-table-column prop="tag" label="标签" width="110" />
        <el-table-column prop="description" label="描述" width="120" />
        <el-table-column label="质检备注">
          <template #default="{ row }">{{ row.latest_qc?.note }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220">
          <template #default="{ row }">
            <el-button size="small" type="success" @click="decide(row, 'ACCEPT')">顾客接受（可交付）</el-button>
            <el-button size="small" type="warning" @click="decide(row, 'REWORK')">要求返工</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../api'

const pendingApprovals = ref([])
const changes = ref([])
const programChanges = ref([])
const pendingCustomer = ref([])

async function load() {
  const [{ data: orders }, { data: ch }, { data: pc }, { data: pending }] = await Promise.all([
    api.get('/orders'), api.get('/changes'), api.get('/program-changes'), api.get('/qc/pending-customer'),
  ])
  const details = await Promise.all(orders.map((o) => api.get(`/orders/${o.id}`)))
  const list = []
  details.forEach(({ data: d }) => {
    d.garments.forEach((g) => {
      if (g.status === 'RECEIVED') list.push({ ...g, order_code: d.code })
    })
  })
  pendingApprovals.value = list
  changes.value = ch.filter((c) => c.status === 'PENDING')
  programChanges.value = pc.filter((c) => c.status === 'PENDING')
  pendingCustomer.value = pending
}

async function askCustomerName(title) {
  const { value } = await ElMessageBox.prompt('请输入顾客姓名以登记确认', title, {
    confirmButtonText: '确认', cancelButtonText: '取消', inputPlaceholder: '顾客姓名',
  })
  return value
}

async function approve(row) {
  const name = await askCustomerName(`批准 ${row.tag} 的程序`)
  await api.post(`/garments/${row.id}/approve`, { customer_name: name })
  ElMessage.success('已批准')
  await load()
}

async function confirmChange(row, ok) {
  const name = await askCustomerName(`${ok ? '确认' : '拒绝'}变更 #${row.id}`)
  await api.post(`/changes/${row.id}/${ok ? 'confirm' : 'reject'}`, { customer_name: name })
  ElMessage.success('已登记')
  await load()
}

async function confirmProgramChange(row, ok) {
  const name = await askCustomerName(`${ok ? '确认' : '拒绝'}程序变更 #${row.id}`)
  await api.post(`/program-changes/${row.id}/${ok ? 'confirm' : 'reject'}`, { customer_name: name })
  ElMessage.success('已登记')
  await load()
}

async function decide(row, decision) {
  const name = await askCustomerName(`顾客决定 ${row.tag}`)
  await api.post(`/garments/${row.id}/customer-decision`, { decision, customer_name: name })
  ElMessage.success('已登记顾客决定')
  await load()
}

onMounted(load)
</script>
