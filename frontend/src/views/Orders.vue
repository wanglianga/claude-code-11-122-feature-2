<template>
  <div>
    <el-card class="page-card">
      <template #header>订单追踪（展开每件：当前位置 / 质量状态 / 批准依据 / 仍未完成的责任）</template>
      <el-table :data="orders" size="small" @expand-change="loadDetail" row-key="id">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div v-if="details[row.id]" style="padding: 8px 24px">
              <h4>衣物明细</h4>
              <el-table :data="details[row.id].garments" size="small" border>
                <el-table-column prop="tag" label="标签" width="100" />
                <el-table-column prop="description" label="描述" width="90" />
                <el-table-column label="照片" width="70">
                  <template #default="{ row: g }">
                    <el-image v-if="g.photo_url" :src="g.photo_url" fit="cover" style="width: 40px; height: 40px"
                              :preview-src-list="[g.photo_url]" preview-teleported />
                    <span v-else class="muted">无</span>
                  </template>
                </el-table-column>
                <el-table-column prop="location" label="当前位置" width="160" />
                <el-table-column label="质量状态" width="130">
                  <template #default="{ row: g }">
                    <el-tag v-if="g.latest_qc" size="small"
                            :type="{ DELIVERABLE: 'success', REWORK: 'warning', PENDING_CUSTOMER: 'danger' }[g.latest_qc.result]">
                      {{ { DELIVERABLE: '可交付', REWORK: '返工', PENDING_CUSTOMER: '待顾客决定' }[g.latest_qc.result] }}
                    </el-tag>
                    <span v-else class="muted">未质检</span>
                    <div v-if="g.rework_count" class="muted">返工 {{ g.rework_count }} 次</div>
                  </template>
                </el-table-column>
                <el-table-column label="批准依据" width="200">
                  <template #default="{ row: g }">
                    <span v-if="g.approved_program">
                      {{ g.approved_program.name }} · {{ g.approved_by }} 批准
                      <span class="muted">T+{{ g.approved_sim }}</span>
                    </span>
                    <span v-else class="muted">未批准</span>
                  </template>
                </el-table-column>
                <el-table-column prop="responsibility" label="责任" min-width="170" />
                <el-table-column label="可拆部件" width="200">
                  <template #default="{ row: g }">
                    <template v-if="g.parts && g.parts.length">
                      <el-tag v-for="p in g.parts" :key="p.id" size="small"
                              :type="p.resolved ? 'success' : (p.status === 'MISSING' ? 'danger' : 'warning')"
                              effect="plain" style="margin: 1px">
                        {{ p.tag }}·{{ p.position }}
                      </el-tag>
                    </template>
                    <span v-else class="muted">无</span>
                  </template>
                </el-table-column>
                <el-table-column prop="status" label="状态码" width="140" />
              </el-table>
              <h4 style="margin-top: 16px">事件流水</h4>
              <el-timeline style="padding-left: 4px">
                <el-timeline-item v-for="e in details[row.id].events" :key="e.id"
                                  :timestamp="`T+${e.sim_now} · ${e.actor} · ${e.action}`" size="small">
                  {{ e.detail }}
                </el-timeline-item>
              </el-timeline>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="单号" width="100" />
        <el-table-column prop="customer.name" label="顾客" width="110" />
        <el-table-column label="确认数量" width="90">
          <template #default="{ row }">{{ row.intake_count ?? '未确认' }}</template>
        </el-table-column>
        <el-table-column label="已交付" width="80">
          <template #default="{ row }">{{ row.delivered_count }}</template>
        </el-table-column>
        <el-table-column label="未完成责任" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.outstanding_count ? 'warning' : 'success'">
              {{ row.outstanding_count }} 件
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="订单状态">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'COMPLETED' ? 'success' : 'info'">
              {{ row.status === 'COMPLETED' ? '完成（全部交付/撤件）' : '进行中' }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../api'

const orders = ref([])
const details = ref({})

async function load() {
  const { data } = await api.get('/orders')
  orders.value = data
}

async function loadDetail(row, expanded) {
  if (!expanded.length) return
  const { data } = await api.get(`/orders/${row.id}`)
  details.value = { ...details.value, [row.id]: data }
}

onMounted(load)
</script>
