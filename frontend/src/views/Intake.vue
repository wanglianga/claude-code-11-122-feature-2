<template>
  <div>
    <el-row :gutter="16">
      <el-col :span="9">
        <el-card class="page-card">
          <template #header>新建订单</template>
          <el-form label-width="70px">
            <el-form-item label="顾客姓名"><el-input v-model="newOrder.customer_name" /></el-form-item>
            <el-form-item label="手机号"><el-input v-model="newOrder.customer_phone" /></el-form-item>
            <el-button type="primary" @click="createOrder">开单收衣</el-button>
          </el-form>
        </el-card>
        <el-card class="page-card">
          <template #header>订单列表（点击选择）</template>
          <el-table :data="orders" size="small" highlight-current-row @current-change="selectOrder" max-height="520">
            <el-table-column prop="code" label="单号" width="90" />
            <el-table-column prop="customer.name" label="顾客" width="80" />
            <el-table-column label="数量" width="70">
              <template #default="{ row }">{{ row.intake_count ?? '未确认' }}</template>
            </el-table-column>
            <el-table-column label="交付/在店" width="90">
              <template #default="{ row }">{{ row.delivered_count }}/{{ row.outstanding_count + row.delivered_count }}</template>
            </el-table-column>
            <el-table-column label="状态">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'COMPLETED' ? 'success' : 'info'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
      <el-col :span="15">
        <el-card v-if="current" class="page-card">
          <template #header>
            <span>订单 {{ current.code }} · {{ current.customer.name }}</span>
            <el-tag v-if="current.intake_count !== null" type="success" style="margin-left: 8px">
              数量已确认 {{ current.intake_count }} 件（{{ current.count_confirmed_by }}）
            </el-tag>
            <el-tag v-else type="warning" style="margin-left: 8px">数量待顾客确认</el-tag>
          </template>
          <el-table :data="current.garments" size="small">
            <el-table-column prop="tag" label="标签" width="110" />
            <el-table-column prop="description" label="描述" width="90" />
            <el-table-column label="照片" width="90">
              <template #default="{ row }">
                <el-image v-if="row.photo_url" :src="row.photo_url" fit="cover"
                          style="width: 48px; height: 48px" :preview-src-list="[row.photo_url]" preview-teleported />
                <el-upload v-else :show-file-list="false" accept="image/*"
                           :http-request="(o) => uploadPhoto(row, o.file)">
                  <el-button size="small">上传</el-button>
                </el-upload>
              </template>
            </el-table-column>
            <el-table-column prop="damage_notes" label="原有破损" width="110" show-overflow-tooltip />
            <el-table-column prop="stain_estimate" label="污渍预估（非保证）" width="130" show-overflow-tooltip />
            <el-table-column label="程序" min-width="150">
              <template #default="{ row }">
                <el-tag v-if="row.approved_program" type="success" size="small">
                  已批准：{{ row.approved_program.name }}
                </el-tag>
                <el-select v-else size="small" :model-value="row.proposed_program?.id"
                           placeholder="建议程序" style="width: 130px"
                           @update:model-value="(v) => propose(row, v)">
                  <el-option v-for="p in programs" :key="p.id" :label="p.name" :value="p.id" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column prop="location" label="位置" min-width="130" />
          </el-table>
          <div style="margin-top: 12px">
            <template v-if="current.intake_count === null">
              <el-button type="primary" @click="addDialog = true">登记衣物</el-button>
              <el-button type="success" :disabled="!current.garments.length" @click="confirmCount">
                顾客确认数量（{{ current.garments.length }} 件）
              </el-button>
            </template>
            <template v-else>
              <el-button type="primary" @click="openAddChange">申请新增件（双方确认）</el-button>
              <el-button type="warning" @click="removeDialog = true">申请撤件（双方确认）</el-button>
            </template>
          </div>
        </el-card>
        <el-empty v-else description="请选择或新建订单" />
      </el-col>
    </el-row>

    <el-dialog v-model="addDialog" title="登记衣物" width="640px">
      <el-form label-width="110px">
        <el-form-item label="独立标签" required>
          <el-input v-model="garmentForm.tag" placeholder="全店唯一，重复将被拒绝" />
        </el-form-item>
        <el-form-item label="描述"><el-input v-model="garmentForm.description" placeholder="如：蓝色外套" /></el-form-item>
        <el-form-item label="织物（虚构）">
          <el-select v-model="garmentForm.fabric" style="width: 220px">
            <el-option v-for="f in fabrics" :key="f" :label="f" :value="f" />
          </el-select>
        </el-form-item>
        <el-form-item label="颜色"><el-input v-model="garmentForm.color" style="width: 220px" /></el-form-item>
        <el-form-item label="原有破损"><el-input v-model="garmentForm.damage_notes" type="textarea" placeholder="收衣时如实记录" /></el-form-item>
        <el-form-item label="污渍效果预估">
          <el-input v-model="garmentForm.stain_estimate" type="textarea"
                    placeholder="仅为预估，不能写成保证（如：预估可淡化，不作保证）" />
        </el-form-item>
        <el-form-item label="建议程序">
          <el-select v-model="garmentForm.proposed_program_id" style="width: 220px">
            <el-option v-for="p in programs" :key="p.id" :label="`${p.name}（${p.minutes}分钟）`" :value="p.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addDialog = false">取消</el-button>
        <el-button type="primary" @click="addGarment">登记</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="addChangeDialog" title="申请新增件（须顾客确认后生效）" width="500px">
      <el-form label-width="90px">
        <el-form-item label="新件标签"><el-input v-model="addChangeForm.tag" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="addChangeForm.description" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addChangeDialog = false">取消</el-button>
        <el-button type="primary" @click="submitAddChange">提交申请</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="removeDialog" title="申请撤件（须顾客确认后生效）" width="500px">
      <el-checkbox-group v-model="removeIds">
        <div v-for="g in removable" :key="g.id">
          <el-checkbox :value="g.id">{{ g.tag }} · {{ g.description }}（{{ g.status }}）</el-checkbox>
        </div>
      </el-checkbox-group>
      <p class="muted">已入批/机内/已交付的衣物不能撤件。</p>
      <template #footer>
        <el-button @click="removeDialog = false">取消</el-button>
        <el-button type="warning" :disabled="!removeIds.length" @click="submitRemoveChange">提交申请</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../api'

const fabrics = ['云绒（虚构）', '星麻（虚构）', '幻丝（虚构）', '雾棉（虚构）']
const orders = ref([])
const current = ref(null)
const programs = ref([])
const newOrder = ref({ customer_name: '', customer_phone: '' })
const addDialog = ref(false)
const addChangeDialog = ref(false)
const removeDialog = ref(false)
const removeIds = ref([])
const garmentForm = ref({})
const addChangeForm = ref({})

const removable = computed(() =>
  (current.value?.garments || []).filter((g) => ['RECEIVED', 'APPROVED'].includes(g.status))
)

async function load() {
  const [{ data: os }, { data: ps }] = await Promise.all([
    api.get('/orders'), api.get('/programs'),
  ])
  orders.value = os
  programs.value = ps
  if (current.value) await selectOrder(os.find((o) => o.id === current.value.id) || null)
}

async function selectOrder(row) {
  if (!row) return
  const { data } = await api.get(`/orders/${row.id}`)
  current.value = data
}

async function createOrder() {
  await api.post('/orders', newOrder.value)
  ElMessage.success('订单已创建')
  newOrder.value = { customer_name: '', customer_phone: '' }
  await load()
}

async function addGarment() {
  await api.post(`/orders/${current.value.id}/garments`, garmentForm.value)
  ElMessage.success('已登记')
  addDialog.value = false
  garmentForm.value = {}
  await load()
}

async function uploadPhoto(row, file) {
  const fd = new FormData()
  fd.append('file', file)
  await api.post(`/garments/${row.id}/photo`, fd)
  ElMessage.success('照片已上传')
  await load()
}

async function propose(row, programId) {
  await api.patch(`/garments/${row.id}/program`, { program_id: programId })
  ElMessage.success('建议程序已更新（待顾客批准）')
  await load()
}

async function confirmCount() {
  const { value } = await ElMessageBox.prompt(
    `请顾客确认本单共 ${current.value.garments.length} 件。确认后数量固定，新增/撤件须另走双方确认。`,
    '顾客确认数量',
    { confirmButtonText: '顾客确认', cancelButtonText: '取消', inputPlaceholder: '顾客姓名', inputValue: current.value.customer.name }
  )
  await api.post(`/orders/${current.value.id}/confirm-count`, { customer_name: value })
  ElMessage.success('数量已确认固定')
  await load()
}

function openAddChange() {
  addChangeForm.value = {}
  addChangeDialog.value = true
}

async function submitAddChange() {
  await api.post(`/orders/${current.value.id}/changes`, {
    type: 'ADD',
    garments: [{ tag: addChangeForm.value.tag, description: addChangeForm.value.description || '' }],
  })
  ElMessage.success('新增件申请已登记，请到「顾客确认」页由顾客确认')
  addChangeDialog.value = false
}

async function submitRemoveChange() {
  await api.post(`/orders/${current.value.id}/changes`, { type: 'REMOVE', garment_ids: removeIds.value })
  ElMessage.success('撤件申请已登记，请到「顾客确认」页由顾客确认')
  removeDialog.value = false
  removeIds.value = []
}

onMounted(load)
</script>
