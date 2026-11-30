<template>
  <div>
    <el-alert type="info" class="page-card" :closable="false"
              title="逐件质检：结束回执只代表出机，不等于已质检。每件记录：可交付 / 返工 / 待顾客决定。" />
    <el-card class="page-card">
      <template #header>待质检（已出机）（{{ pending.length }}）</template>
      <el-table :data="pending" size="small">
        <el-table-column prop="tag" label="标签" width="110" />
        <el-table-column prop="description" label="描述" width="110" />
        <el-table-column label="照片" width="80">
          <template #default="{ row }">
            <el-image v-if="row.photo_url" :src="row.photo_url" fit="cover" style="width: 44px; height: 44px"
                      :preview-src-list="[row.photo_url]" preview-teleported />
            <span v-else class="muted">无</span>
          </template>
        </el-table-column>
        <el-table-column label="已批准程序" width="110">
          <template #default="{ row }">{{ row.approved_program?.name }}</template>
        </el-table-column>
        <el-table-column prop="damage_notes" label="原有破损" width="120" show-overflow-tooltip />
        <el-table-column prop="stain_estimate" label="污渍预估（非保证）" width="140" show-overflow-tooltip />
        <el-table-column label="质检结论" width="150">
          <template #default="{ row }">
            <el-select v-model="row._result" size="small" placeholder="选择结论">
              <el-option label="可交付" value="DELIVERABLE" />
              <el-option label="返工" value="REWORK" />
              <el-option label="待顾客决定" value="PENDING_CUSTOMER" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="备注" min-width="140">
          <template #default="{ row }">
            <el-input v-model="row._note" size="small" placeholder="如：领口污渍淡化程度" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button size="small" type="primary" :disabled="!row._result" @click="submit(row)">记录</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!pending.length" description="暂无待质检衣物" :image-size="60" />
    </el-card>

    <el-card class="page-card">
      <template #header>待顾客决定（请到「顾客确认」页登记决定）（{{ pendingCustomer.length }}）</template>
      <el-table :data="pendingCustomer" size="small">
        <el-table-column prop="tag" label="标签" width="110" />
        <el-table-column prop="description" label="描述" width="120" />
        <el-table-column label="质检备注">
          <template #default="{ row }">{{ row.latest_qc?.note }}</template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api from '../api'

const pending = ref([])
const pendingCustomer = ref([])

async function load() {
  const [{ data: p }, { data: pc }] = await Promise.all([
    api.get('/qc/pending'), api.get('/qc/pending-customer'),
  ])
  pending.value = p.map((g) => ({ ...g, _result: '', _note: '' }))
  pendingCustomer.value = pc
}

async function submit(row) {
  await api.post(`/garments/${row.id}/qc`, { result: row._result, note: row._note || '' })
  ElMessage.success(`已记录 ${row.tag} 质检结论`)
  await load()
}

onMounted(load)
</script>
