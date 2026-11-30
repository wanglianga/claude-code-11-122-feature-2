<template>
  <div>
    <el-alert type="warning" class="page-card" :closable="false"
              title="带可拆腰带/领饰的衣物分开处理：取衣时顾客拿回原来那一套，不做外观相近的替换。父衣先洗完但附件在外时只能显示“待齐套”，缺件父衣不得交付。" />
    <el-alert type="info" class="page-card" :closable="false"
              title="同型号也不得默认互换；装回须核父衣/连接位置/实际处理状态；授权替换须顾客明确接受并保留原件处置。袋号不是父衣号。" />

    <el-row :gutter="16">
      <el-col :span="14">
        <el-card class="page-card">
          <template #header>
            可拆部件清单
            <span style="float: right">
              <el-button size="small" @click="loadDemo">载入可拆部件演示</el-button>
              <el-button size="small" @click="load">刷新</el-button>
            </span>
          </template>
          <el-table :data="parts" size="small" row-key="id" max-height="420">
            <el-table-column prop="tag" label="部件标签" width="130" />
            <el-table-column label="父衣" width="130">
              <template #default="{ row }">{{ row.parent_garment_tag }}</template>
            </el-table-column>
            <el-table-column prop="kind" label="类别" width="60" />
            <el-table-column prop="position" label="连接位置" width="80" />
            <el-table-column prop="model_code" label="型号" width="80" />
            <el-table-column label="状态" width="120">
              <template #default="{ row }">
                <el-tag size="small" :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="下一位责任" min-width="150">
              <template #default="{ row }">
                <span class="muted">{{ row.next_responsible }}</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="230">
              <template #default="{ row }">
                <el-button v-if="row.status === 'DECLARED'" size="small" @click="act(row, 'detach')">拆卸</el-button>
                <template v-if="row.status === 'DETACHED'">
                  <el-button size="small" type="primary" @click="openHandoff(row)">逐件移交</el-button>
                  <el-button size="small" @click="openAddToBag(row)">装入袋</el-button>
                </template>
                <el-button v-if="row.status === 'OUT'" size="small" type="success" @click="act(row, 'process')">工位完成</el-button>
                <el-button v-if="row.status === 'PROCESSED'" size="small" @click="act(row, 'return')">返店待装</el-button>
                <el-button v-if="row.status === 'RETURNED'" size="small" type="warning" @click="openAssemble(row)">装回父衣</el-button>
                <el-button v-if="!['ASSEMBLED','REPLACED'].includes(row.status)" size="small" type="danger"
                           @click="markMissing(row)">遗失</el-button>
                <el-button v-if="!['ASSEMBLED','REPLACED'].includes(row.status)" size="small"
                           @click="openReplace(row)">授权替换</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>

        <el-card class="page-card">
          <template #header>
            封签周转袋（同目的附件一次交袋，少扫码但要等袋内齐备）
            <el-button size="small" type="primary" style="float: right" @click="newBagDialog = true">新建袋</el-button>
          </template>
          <el-table :data="bags" size="small" max-height="320">
            <el-table-column prop="code" label="袋号（非父衣号）" width="140" />
            <el-table-column prop="station" label="目的工位" width="120" />
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="bagType(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="袋内明细" min-width="160">
              <template #default="{ row }">
                <span v-for="it in row.items" :key="it.id" style="margin-right: 6px">
                  <el-tag size="small" effect="plain">{{ it.tag }}({{ it.status }})</el-tag>
                </span>
                <span v-if="!row.items.length" class="muted">空</span>
              </template>
            </el-table-column>
            <el-table-column label="封签/开袋" width="150">
              <template #default="{ row }">
                <div v-if="row.seal_serial" class="muted">签:{{ row.seal_serial }}</div>
                <div v-if="row.reopen_count" class="muted">开袋 {{ row.reopen_count }} 次</div>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="300">
              <template #default="{ row }">
                <el-button v-if="['OPEN','OPENED'].includes(row.status)" size="small" type="primary" @click="bagSeal(row)">封签</el-button>
                <el-button v-if="row.status === 'SEALED'" size="small" type="success" @click="bagHandoff(row)">整袋交接</el-button>
                <el-button v-if="['SEALED','AT_STATION'].includes(row.status)" size="small" type="warning" @click="bagReopen(row)">登记开袋</el-button>
                <el-button v-if="['AT_STATION','OPENED','SEALED'].includes(row.status)" size="small" @click="bagReturn(row)">整袋返店</el-button>
                <el-button size="small" @click="scanSealDialog = { visible: true, bag: row, serial: '' }">扫封签</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>

      <el-col :span="10">
        <el-card class="page-card">
          <template #header>齐套复验 / 缺件父衣</template>
          <el-select v-model="checkGarmentId" placeholder="选择衣物核对齐套" filterable style="width: 100%"
                     @change="loadCompleteness">
            <el-option v-for="g in allGarments" :key="g.id" :value="g.id"
                       :label="`${g.tag} · ${g.status}${g.has_open_parts ? '（缺件）' : ''}`" />
          </el-select>
          <div v-if="completeness" style="margin-top: 12px">
            <el-tag :type="completeness.deliverable ? 'success' : 'warning'" size="small">
              {{ completeness.deliverable ? '齐套 · 可交付' : '待齐套 · 不可交付' }}
            </el-tag>
            <p class="muted" style="margin: 6px 0">{{ completeness.blocked_reason || '父衣达标且全部附件已装回/授权替换' }}</p>
            <p>部件：共 {{ completeness.total_parts }}，已装回 {{ completeness.assembled_parts }}，授权替换 {{ completeness.replaced_parts }}</p>
            <p>下一位责任：<b>{{ completeness.next_responsible }}</b></p>
            <el-table :data="completeness.parts" size="small" border>
              <el-table-column prop="tag" label="部件" width="120" />
              <el-table-column prop="position" label="位置" width="70" />
              <el-table-column label="状态" width="110">
                <template #default="{ row }">
                  <el-tag size="small">{{ statusLabel(row.status) }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="next_responsible" label="下一位责任" />
            </el-table>
            <el-button size="small" style="margin-top: 8px" @click="setCheck">执行齐套复验</el-button>
          </div>
          <el-empty v-else description="选择衣物以复验齐套" :image-size="60" />
        </el-card>

        <el-card class="page-card">
          <template #header>交接对比：0/2/4 分钟三件附件</template>
          <el-button size="small" @click="loadComparison">载入计算</el-button>
          <div v-if="comparison" style="margin-top: 8px">
            <el-table :data="comparisonRows" size="small" border>
              <el-table-column prop="mode" label="方式" width="100" />
              <el-table-column prop="handoffs" label="交接次数" width="80" />
              <el-table-column prop="scans" label="扫码次数" width="80" />
              <el-table-column prop="wait" label="最早件等待" width="100" />
            </el-table>
            <p class="muted" style="margin-top: 6px">{{ comparison.conclusion }}</p>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 逐件移交 -->
    <el-dialog v-model="handoffDialog.visible" title="逐件移至工位" width="420px">
      <el-form label-width="90px">
        <el-form-item label="目的工位"><el-input v-model="handoffDialog.station" placeholder="如：外工位-皮革护理" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="handoffDialog.visible = false">取消</el-button>
        <el-button type="primary" @click="doHandoff">移交（逐件扫码）</el-button>
      </template>
    </el-dialog>

    <!-- 装入袋 -->
    <el-dialog v-model="addToBagDialog.visible" title="装入封签袋" width="420px">
      <el-form label-width="90px">
        <el-form-item label="选择袋">
          <el-select v-model="addToBagDialog.bagId" style="width: 100%">
            <el-option v-for="b in openableBags" :key="b.id" :value="b.id"
                       :label="`${b.code}（${b.station}·${b.status}）`" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addToBagDialog.visible = false">取消</el-button>
        <el-button type="primary" :disabled="!addToBagDialog.bagId" @click="doAddToBag">装入并登记明细</el-button>
      </template>
    </el-dialog>

    <!-- 装回父衣 -->
    <el-dialog v-model="assembleDialog.visible" title="装回父衣（核对父衣 / 连接位置 / 实际处理状态）" width="520px">
      <el-form label-width="110px">
        <el-form-item label="父衣">
          <el-select v-model="assembleDialog.parentId" style="width: 100%">
            <el-option v-for="g in allGarments" :key="g.id" :value="g.id" :label="`${g.tag}（#${g.id}）`" />
          </el-select>
        </el-form-item>
        <el-form-item label="连接位置"><el-input v-model="assembleDialog.position" /></el-form-item>
        <p class="muted">系统将校验：部件所属父衣、记录位置、以及是否已实际处理完毕并返店。同型号也不得默认互换。</p>
      </el-form>
      <template #footer>
        <el-button @click="assembleDialog.visible = false">取消</el-button>
        <el-button type="primary" @click="doAssemble">装回</el-button>
        <el-button type="danger" plain @click="doAssembleFail">重装失败（记录已做部分）</el-button>
      </template>
    </el-dialog>

    <!-- 授权替换 -->
    <el-dialog v-model="replaceDialog.visible" title="授权同型号替换（须顾客明确接受）" width="500px">
      <el-form label-width="110px">
        <el-form-item label="顾客姓名"><el-input v-model="replaceDialog.customer" /></el-form-item>
        <el-form-item label="原件处置"><el-input v-model="replaceDialog.disposition" type="textarea" placeholder="保留原件处置方式（必填）" /></el-form-item>
        <el-form-item label="原因"><el-input v-model="replaceDialog.reason" placeholder="如：遗失" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="replaceDialog.visible = false">取消</el-button>
        <el-button type="warning" @click="doReplace">顾客明确接受并替换</el-button>
      </template>
    </el-dialog>

    <!-- 新建袋 -->
    <el-dialog v-model="newBagDialog" title="新建封签袋" width="420px">
      <el-form label-width="90px">
        <el-form-item label="目的工位"><el-input v-model="newBagStation" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="newBagDialog = false">取消</el-button>
        <el-button type="primary" @click="createBag">创建</el-button>
      </template>
    </el-dialog>

    <!-- 扫封签 -->
    <el-dialog v-model="scanSealDialog.visible" title="扫描封签（袋被拆开后旧签作废）" width="420px">
      <el-input v-model="scanSealDialog.serial" placeholder="输入封签号" />
      <template #footer>
        <el-button @click="scanSealDialog.visible = false">取消</el-button>
        <el-button type="primary" @click="doScanSeal">校验封签</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../api'

const parts = ref([])
const bags = ref([])
const allGarments = ref([])
const completeness = ref(null)
const checkGarmentId = ref(null)
const comparison = ref(null)
const newBagDialog = ref(false)
const newBagStation = ref('')
const handoffDialog = reactive({ visible: false, row: null, station: '' })
const addToBagDialog = reactive({ visible: false, row: null, bagId: null })
const assembleDialog = reactive({ visible: false, row: null, parentId: null, position: '' })
const replaceDialog = reactive({ visible: false, row: null, customer: '', disposition: '', reason: '' })
const scanSealDialog = reactive({ visible: false, bag: null, serial: '' })

const openableBags = computed(() => bags.value.filter((b) => ['OPEN', 'OPENED'].includes(b.status)))
const comparisonRows = computed(() => comparison.value ? [
  { mode: '逐件移交', handoffs: comparison.value.per_part.handoffs, scans: comparison.value.per_part.scans,
    wait: `${comparison.value.per_part.earliest_part_wait}′` },
  { mode: '封袋交接', handoffs: comparison.value.bag.handoffs, scans: comparison.value.bag.scans,
    wait: `${comparison.value.bag.earliest_part_wait}′` },
] : [])

const STATUS_LABELS = {
  DECLARED: '已声明', DETACHED: '已拆卸', OUT: '外工位/袋中', PROCESSED: '工位已完成',
  RETURNED: '已返店待装', ASSEMBLED: '已装回', MISSING: '遗失', REPLACED: '已授权替换',
}
function statusLabel(s) { return STATUS_LABELS[s] || s }
function statusType(s) {
  return { ASSEMBLED: 'success', REPLACED: 'success', MISSING: 'danger', OUT: 'warning',
           PROCESSED: 'warning', RETURNED: 'primary' }[s] || 'info'
}
function bagType(s) {
  return { SEALED: 'primary', AT_STATION: 'warning', OPENED: 'danger', RETURNED: 'success' }[s] || 'info'
}

async function load() {
  const [{ data: ps }, { data: bs }, { data: os }] = await Promise.all([
    api.get('/parts'), api.get('/bags'), api.get('/orders'),
  ])
  parts.value = ps
  bags.value = bs
  const details = await Promise.all(os.map((o) => api.get(`/orders/${o.id}`)))
  allGarments.value = details.flatMap(({ data: d }) => d.garments)
  if (checkGarmentId.value) await loadCompleteness()
}

async function loadDemo() {
  try {
    const { data } = await api.post('/demo/part-scenario')
    ElMessage.success(`已载入可拆部件演示：父衣 ${data.parent_garment.tag}，3 件可拆部件`)
  } catch (e) { /* 已存在时提示 */ }
  await load()
  const demo = allGarments.value.find((g) => g.tag === 'DEMO-PART-001')
  if (demo) { checkGarmentId.value = demo.id; await loadCompleteness() }
}

async function act(row, action) {
  const body = action === 'process' ? { note: '工位完成' } : {}
  await api.post(`/parts/${row.id}/${action}`, body)
  ElMessage.success('已更新')
  await load()
}

function openHandoff(row) {
  handoffDialog.row = row
  handoffDialog.station = row.station || '外工位-通用'
  handoffDialog.visible = true
}
async function doHandoff() {
  await api.post(`/parts/${handoffDialog.row.id}/handoff`, { to_station: handoffDialog.station })
  handoffDialog.visible = false
  ElMessage.success('已逐件移交')
  await load()
}

function openAddToBag(row) {
  addToBagDialog.row = row
  addToBagDialog.bagId = openableBags.value[0]?.id || null
  addToBagDialog.visible = true
}
async function doAddToBag() {
  await api.post(`/bags/${addToBagDialog.bagId}/items`, { part_id: addToBagDialog.row.id })
  addToBagDialog.visible = false
  ElMessage.success('已装入袋并登记逐件明细')
  await load()
}

function openAssemble(row) {
  assembleDialog.row = row
  assembleDialog.parentId = row.parent_garment_id
  assembleDialog.position = row.position
  assembleDialog.visible = true
}
async function doAssemble() {
  try {
    await api.post(`/parts/${assembleDialog.row.id}/assemble`,
      { parent_garment_id: assembleDialog.parentId, position: assembleDialog.position })
    ElMessage.success('已装回，符合父衣/位置/处理状态校验')
    assembleDialog.visible = false
    await load()
  } catch (e) { /* 拦截已提示 */ }
}
async function doAssembleFail() {
  const { value } = await ElMessageBox.prompt('记录实际已做部分（取消/失败不等于自动回装）', '重装失败',
    { inputPlaceholder: '如：已对齐左扣，右扣未固定' })
  await api.post(`/parts/${assembleDialog.row.id}/assemble`,
    { parent_garment_id: assembleDialog.parentId, position: assembleDialog.position,
      failed: true, note: value })
  ElMessage.warning('已记录重装失败；部件仍未装回')
  assembleDialog.visible = false
  await load()
}

async function markMissing(row) {
  const { value } = await ElMessageBox.prompt('登记遗失备注', `标记 ${row.tag} 遗失`,
    { inputPlaceholder: '如：外工位清点缺失' })
  await api.post(`/parts/${row.id}/mark-missing`, { note: value })
  ElMessage.warning('已登记遗失；父衣不得齐套，需顾客决定')
  await load()
}

function openReplace(row) {
  replaceDialog.row = row
  replaceDialog.customer = ''
  replaceDialog.disposition = ''
  replaceDialog.reason = '遗失'
  replaceDialog.visible = true
}
async function doReplace() {
  await api.post(`/parts/${replaceDialog.row.id}/authorize-replace`, {
    customer_name: replaceDialog.customer,
    original_disposition: replaceDialog.disposition,
    reason: replaceDialog.reason,
  })
  ElMessage.success('已授权同型号替换（保留原件处置）')
  replaceDialog.visible = false
  await load()
}

async function createBag() {
  await api.post('/bags', { station: newBagStation.value })
  newBagDialog.value = false
  newBagStation.value = ''
  ElMessage.success('封签袋已创建')
  await load()
}
async function bagSeal(row) {
  await api.post(`/bags/${row.id}/seal`)
  ElMessage.success('已封签')
  await load()
}
async function bagHandoff(row) {
  await api.post(`/bags/${row.id}/handoff`)
  ElMessage.success('整袋一次交接（少扫码）')
  await load()
}
async function bagReopen(row) {
  await ElMessageBox.confirm('登记开袋将作废当前封签，旧封签扫码将失效。继续？', '登记开袋', { type: 'warning' })
  await api.post(`/bags/${row.id}/reopen`, { reason: '临时取件' })
  ElMessage.warning('已开袋，原封签作废')
  await load()
}
async function bagReturn(row) {
  const { data } = await api.post(`/bags/${row.id}/return`)
  ElMessage.success(`整袋返店：返店 ${data.returned_parts.length} 件，留外 ${data.not_ready_parts.length} 件`)
  await load()
}
async function doScanSeal() {
  try {
    await api.post(`/bags/${scanSealDialog.bag.id}/scan-seal`, { seal_serial: scanSealDialog.serial })
    ElMessage.success('封签有效')
    scanSealDialog.visible = false
  } catch (e) { /* 拦截已提示 */ }
}

async function loadCompleteness() {
  if (!checkGarmentId.value) return
  const { data } = await api.get(`/garments/${checkGarmentId.value}/completeness`)
  completeness.value = data
}
async function setCheck() {
  const { data } = await api.post(`/garments/${checkGarmentId.value}/set-check`)
  completeness.value = data
  ElMessage.success(data.deliverable ? '齐套复验通过 · 可交付' : '仍未齐套')
  await load()
}

async function loadComparison() {
  const { data } = await api.get('/parts/handoff-comparison')
  comparison.value = data
}

onMounted(load)
</script>