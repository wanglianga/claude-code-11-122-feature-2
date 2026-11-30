<template>
  <div>
    <el-row :gutter="16">
      <el-col :span="9">
        <el-card class="page-card">
          <template #header>开启取衣</template>
          <el-select v-model="orderId" placeholder="选择订单" style="width: 100%" filterable>
            <el-option v-for="o in pickupable" :key="o.id" :value="o.id"
                       :label="`${o.code} · ${o.customer.name}（可取 ${o.readyCount} 件）`" />
          </el-select>
          <el-button type="primary" style="margin-top: 10px" :disabled="!orderId" @click="openPickup">
            开启取衣单
          </el-button>
          <el-divider />
          <p class="muted">顾客可一次领全部已就绪衣物，也可明确领部分；扫描交付只减少实际领走的件，余件仍由门店负责。</p>
        </el-card>
      </el-col>
      <el-col :span="15">
        <el-card v-if="pickup" class="page-card">
          <template #header>
            取衣单 #{{ pickup.id }} · 订单 {{ pickup.order_code }}
            <el-tag size="small" style="margin-left: 8px">{{ pickup.status }}</el-tag>
          </template>
          <template v-if="pickup.status === 'OPEN'">
            <el-input v-model="tag" placeholder="扫描/输入衣物标签后回车" style="width: 320px"
                      @keyup.enter="scan" ref="scanInput" />
            <el-button type="primary" style="margin-left: 8px" @click="scan">交付此件</el-button>
            <el-button type="success" :disabled="!pickup.remaining_ready.length" @click="scanAll">
              顾客一次领全部（{{ pickup.remaining_ready.length }} 件）
            </el-button>
            <el-button style="float: right" @click="close">关闭取衣单</el-button>
          </template>
          <el-row :gutter="12" style="margin-top: 12px">
            <el-col :span="12">
              <h4>本次已交付（{{ pickup.delivered.length }}）</h4>
              <el-table :data="pickup.delivered" size="small">
                <el-table-column prop="tag" label="标签" />
                <el-table-column prop="description" label="描述" />
              </el-table>
            </el-col>
            <el-col :span="12">
              <h4>仍可取（{{ pickup.remaining_ready.length }}）</h4>
              <el-table :data="pickup.remaining_ready" size="small">
                <el-table-column prop="tag" label="标签" />
                <el-table-column prop="description" label="描述" />
              </el-table>
            </el-col>
          </el-row>
          <el-alert v-if="pickup.awaiting_set && pickup.awaiting_set.length" type="warning"
                    :closable="false" style="margin-top: 12px"
                    title="以下父衣待齐套：可拆部件未装回，不得交付（请勿以袋号或外观相近件替代）" />
          <el-table v-if="pickup.awaiting_set && pickup.awaiting_set.length" :data="pickup.awaiting_set"
                    size="small" style="margin-top: 6px">
            <el-table-column prop="tag" label="缺件父衣" width="130" />
            <el-table-column prop="description" label="描述" width="150" />
            <el-table-column label="缺失可拆部件">
              <template #default="{ row }">
                <el-tag v-for="p in row.open_parts" :key="p.tag" size="small" type="danger"
                        effect="plain" style="margin-right: 6px">
                  {{ p.tag }}（{{ p.kind }}·{{ p.position }}·{{ p.status }}）
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </el-card>

        <el-card v-if="orderDetail" class="page-card">
          <template #header>订单 {{ orderDetail.code }} 未完成责任（{{ orderDetail.outstanding_count }} 件，仍由门店负责）</template>
          <el-table :data="orderDetail.outstanding" size="small">
            <el-table-column prop="tag" label="标签" width="120" />
            <el-table-column prop="location" label="当前位置" width="180" />
            <el-table-column prop="responsibility" label="责任" />
          </el-table>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api from '../api'

const orders = ref([])
const orderDetails = ref({})
const orderId = ref(null)
const pickup = ref(null)
const orderDetail = ref(null)
const tag = ref('')
const scanInput = ref(null)

const pickupable = computed(() =>
  orders.value
    .map((o) => ({ ...o, readyCount: (orderDetails.value[o.id]?.garments || []).filter((g) => g.status === 'READY_PICKUP').length }))
    .filter((o) => o.status !== 'COMPLETED')
)

async function load() {
  const { data: os } = await api.get('/orders')
  orders.value = os
  const details = await Promise.all(os.map((o) => api.get(`/orders/${o.id}`)))
  details.forEach(({ data: d }) => (orderDetails.value[d.id] = d))
  if (pickup.value) {
    const { data } = await api.get(`/pickups/${pickup.value.id}`)
    pickup.value = data
    orderDetail.value = orderDetails.value[data.order_id]
  } else if (orderId.value) {
    orderDetail.value = orderDetails.value[orderId.value]
  }
}

async function openPickup() {
  const { data } = await api.post('/pickups', { order_id: orderId.value })
  pickup.value = data
  orderDetail.value = orderDetails.value[orderId.value]
  ElMessage.success(`取衣单 #${data.id} 已开启`)
}

async function scan() {
  if (!tag.value.trim()) return
  try {
    const { data } = await api.post(`/pickups/${pickup.value.id}/scan`, { tag: tag.value.trim() })
    pickup.value = data
    ElMessage.success(`已交付 ${tag.value.trim()}`)
  } finally {
    tag.value = ''
    scanInput.value?.focus()
    await load()
  }
}

async function scanAll() {
  const { data } = await api.post(`/pickups/${pickup.value.id}/scan-all`)
  pickup.value = data
  ElMessage.success('已全部交付')
  await load()
}

async function close() {
  await api.post(`/pickups/${pickup.value.id}/close`)
  ElMessage.info('取衣单已关闭；未领走的衣物仍由门店负责')
  await load()
}

onMounted(load)
</script>
