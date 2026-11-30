<template>
  <div>
    <el-row :gutter="16">
      <el-col :span="14">
        <el-card class="page-card">
          <template #header>
            已批准待入批衣物
            <el-button size="small" type="primary" style="float: right"
                       :disabled="!selectedGarments.length" @click="batchDialog = true">编入新批</el-button>
          </template>
          <el-table :data="approvedGarments" size="small" @selection-change="(v) => (selectedGarments = v)" max-height="260">
            <el-table-column type="selection" width="40" />
            <el-table-column prop="tag" label="标签" width="110" />
            <el-table-column prop="description" label="描述" width="100" />
            <el-table-column label="已批准程序">
              <template #default="{ row }">{{ row.approved_program?.name }}</template>
            </el-table-column>
            <el-table-column label="返工次数" width="80">
              <template #default="{ row }">{{ row.rework_count }}</template>
            </el-table-column>
          </el-table>
          <p class="muted">同批衣物须已批准同一程序；批次就绪后成员与程序固定，系统不自动合并洗衣批。</p>
        </el-card>

        <el-card class="page-card">
          <template #header>洗衣批</template>
          <el-table :data="batches" size="small" max-height="300">
            <el-table-column prop="code" label="批次" width="90" />
            <el-table-column prop="program.name" label="程序" width="90" />
            <el-table-column label="成员" min-width="160">
              <template #default="{ row }">{{ row.items.map((i) => i.tag).join('、') }}</template>
            </el-table-column>
            <el-table-column label="承诺期限" width="90">
              <template #default="{ row }">T+{{ row.deadline_sim }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="batchTagType(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150">
              <template #default="{ row }">
                <template v-if="row.status === 'DRAFT'">
                  <el-button size="small" type="success" @click="markReady(row)">就绪</el-button>
                  <el-button size="small" type="danger" @click="cancelBatch(row)">取消</el-button>
                </template>
              </template>
            </el-table-column>
          </el-table>
        </el-card>

        <el-card class="page-card">
          <template #header>
            排程（一台设备 · 只调顺序，不改顾客方案）
            <el-button size="small" style="float: right" @click="loadDemo">载入题目样例 A/B 批</el-button>
          </template>
          <el-radio-group v-model="criterion">
            <el-radio-button value="FCFS">先到先做</el-radio-button>
            <el-radio-button value="MIN_CLEANING">期限内调序少清机</el-radio-button>
          </el-radio-group>
          <el-button size="small" style="margin-left: 12px" @click="preview">预览</el-button>
          <el-button size="small" type="primary" :disabled="!previewData || !previewData.feasible || !previewData.entries.length"
                     @click="commit">提交排程</el-button>
          <el-table v-if="previewData" :data="previewData.entries" size="small" style="margin-top: 8px">
            <el-table-column type="index" label="序" width="45" />
            <el-table-column prop="batch_code" label="批次" width="80" />
            <el-table-column prop="program" label="程序" width="90" />
            <el-table-column label="清机" width="60">
              <template #default="{ row }">{{ row.cleaning_minutes }}′</template>
            </el-table-column>
            <el-table-column label="开始" width="70">
              <template #default="{ row }">T+{{ row.planned_start }}</template>
            </el-table-column>
            <el-table-column label="完成" width="70">
              <template #default="{ row }">T+{{ row.planned_finish }}</template>
            </el-table-column>
            <el-table-column label="顾客等待" width="80">
              <template #default="{ row }">{{ row.wait }}′</template>
            </el-table-column>
            <el-table-column label="期限" width="70">
              <template #default="{ row }">T+{{ row.deadline_sim }}</template>
            </el-table-column>
            <el-table-column label="合规" width="70">
              <template #default="{ row }">
                <el-tag size="small" :type="row.late ? 'danger' : 'success'">{{ row.late ? '逾期' : '合规' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
          <p v-if="previewData" class="muted">
            总清机 {{ previewData.total_cleaning }} 分钟 · 顾客总等待 {{ previewData.total_wait }} 分钟 ·
            {{ previewData.feasible ? '全部在承诺期限内' : '存在逾期，不能提交' }}
          </p>
        </el-card>
      </el-col>

      <el-col :span="10">
        <el-card class="page-card">
          <template #header>设备模拟端（本地模拟）</template>
          <div v-if="machineState.machine">
            <p>
              <b>{{ machineState.machine.name }}</b>
              <el-tag size="small" style="margin-left: 8px">{{ machineState.machine.state }}</el-tag>
            </p>
            <p>上一已确认程序：{{ machineState.machine.last_program || '初始（允许任一程序）' }}</p>
            <p>
              虚拟时钟：<b>T+{{ machineState.sim_now }} 分钟</b>
              <el-button size="small" style="margin-left: 8px" @click="tick(1)">+1′</el-button>
              <el-button size="small" @click="tick(5)">+5′</el-button>
              <el-button size="small" :type="autoTick ? 'danger' : 'success'" @click="toggleAuto">
                {{ autoTick ? '停止自动' : '自动走钟' }}
              </el-button>
            </p>
            <el-divider />
            <template v-if="activeRun">
              <el-alert :closable="false" type="warning"
                        :title="`运行 #${activeRun.id} · 批 ${activeRun.batch_code}（${activeRun.program}）· ${activeRun.status}`" />
              <div style="margin-top: 10px">
                <el-button v-if="activeRun.status === 'CLEANING_PENDING'" type="primary" size="small"
                           @click="dev('start-cleaning')">开始清机（需 {{ activeRun.planned_cleaning_minutes }}′）</el-button>
                <template v-if="activeRun.status === 'CLEANING'">
                  <el-button type="success" size="small" @click="dev('confirm-cleaning')">确认清机完成</el-button>
                  <el-button type="danger" size="small" @click="dev('interrupt-cleaning')">模拟清机中断</el-button>
                </template>
                <el-button v-if="activeRun.status === 'AWAIT_ACCEPT'" type="primary" size="small"
                           @click="dev('accept')">设备接收装载（此刻记入机内）</el-button>
                <template v-if="activeRun.status === 'RUNNING'">
                  <el-button type="success" size="small" @click="devFinish(false)">程序结束，发送回执</el-button>
                  <el-button type="danger" size="small" @click="devFinish(true)">模拟回执丢失</el-button>
                </template>
                <el-button v-if="activeRun.status === 'AWAIT_RECEIPT'" type="warning" size="small"
                           @click="dev('resend-receipt')">请求重发结束回执</el-button>
              </div>
              <p class="muted" v-if="activeRun.cleaning_interruptions">清机已中断 {{ activeRun.cleaning_interruptions }} 次</p>
            </template>
            <el-button v-else type="primary" size="small" :disabled="!hasPlanned" @click="startNext">
              启动下一批（开机核实）
            </el-button>
          </div>
        </el-card>

        <el-card class="page-card">
          <template #header>运行队列（计划 vs 实际）</template>
          <el-table :data="machineState.runs" size="small" max-height="420">
            <el-table-column prop="seq" label="序" width="40" />
            <el-table-column prop="batch_code" label="批次" width="80" />
            <el-table-column label="状态" width="120">
              <template #default="{ row }">
                <el-tag size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="计划" width="110">
              <template #default="{ row }">T+{{ row.planned_start }} → T+{{ row.planned_finish }}</template>
            </el-table-column>
            <el-table-column label="实际" min-width="150">
              <template #default="{ row }">
                <span v-if="row.cleaning_done_sim !== null">清机完 T+{{ row.cleaning_done_sim }} </span>
                <span v-if="row.accept_sim !== null">接收 T+{{ row.accept_sim }} </span>
                <span v-if="row.finish_sim !== null">完成 T+{{ row.finish_sim }}</span>
              </template>
            </el-table-column>
            <el-table-column label="顾客等待" width="80">
              <template #default="{ row }">{{ row.wait === null ? '—' : row.wait + '′' }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-dialog v-model="batchDialog" title="编入新批" width="420px">
      <p>已选 {{ selectedGarments.length }} 件，程序：{{ selectedProgram?.name || '（程序不一致）' }}</p>
      <el-form label-width="120px">
        <el-form-item label="承诺完成时刻">
          <el-input-number v-model="deadline" :min="1" /> <span class="muted">T+分钟</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchDialog = false">取消</el-button>
        <el-button type="primary" :disabled="!selectedProgram" @click="createBatch">创建并入批</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import api from '../api'

const approvedGarments = ref([])
const selectedGarments = ref([])
const batches = ref([])
const machineState = ref({ machine: null, runs: [], sim_now: 0 })
const criterion = ref('FCFS')
const previewData = ref(null)
const batchDialog = ref(false)
const deadline = ref(20)
const autoTick = ref(false)
let autoTimer = null

const activeRun = computed(() =>
  machineState.value.runs.find((r) => !['PLANNED', 'DONE'].includes(r.status))
)
const hasPlanned = computed(() => machineState.value.runs.some((r) => r.status === 'PLANNED'))
const selectedProgram = computed(() => {
  if (!selectedGarments.value.length) return null
  const first = selectedGarments.value[0].approved_program
  return selectedGarments.value.every((g) => g.approved_program?.id === first?.id) ? first : null
})

function batchTagType(s) {
  return { DRAFT: 'info', READY: 'warning', QUEUED: 'primary', IN_PROGRESS: 'danger', DONE: 'success', CANCELLED: 'info' }[s] || 'info'
}

async function load() {
  const [{ data: orders }, { data: bs }, { data: ms }] = await Promise.all([
    api.get('/orders'), api.get('/batches'), api.get('/machines/1/state'),
  ])
  const details = await Promise.all(orders.map((o) => api.get(`/orders/${o.id}`)))
  approvedGarments.value = details.flatMap(({ data: d }) =>
    d.garments.filter((g) => g.status === 'APPROVED')
  )
  batches.value = bs.filter((b) => b.status !== 'CANCELLED')
  machineState.value = ms
}

async function createBatch() {
  const { data: batch } = await api.post('/batches', {
    program_id: selectedProgram.value.id,
    deadline_sim: machineState.value.sim_now + deadline.value,
  })
  await api.post(`/batches/${batch.id}/items`, {
    garment_ids: selectedGarments.value.map((g) => g.id),
  })
  ElMessage.success(`批次 ${batch.code} 已创建`)
  batchDialog.value = false
  await load()
}

async function markReady(row) {
  await api.post(`/batches/${row.id}/ready`)
  ElMessage.success(`批次 ${row.code} 就绪，成员与程序固定`)
  await load()
}

async function cancelBatch(row) {
  await api.post(`/batches/${row.id}/cancel`)
  await load()
}

async function preview() {
  const { data } = await api.get(`/machines/1/schedule/preview?criterion=${criterion.value}`)
  previewData.value = data
}

async function commit() {
  await api.post('/machines/1/schedule/commit', { criterion: criterion.value })
  ElMessage.success('排程已提交')
  previewData.value = null
  await load()
}

async function startNext() {
  await api.post('/machines/1/runs/start-next')
  ElMessage.success('开机核实通过')
  await load()
}

async function dev(action) {
  await api.post(`/runs/${activeRun.value.id}/device/${action}`)
  await load()
}

async function devFinish(lose) {
  await api.post(`/runs/${activeRun.value.id}/device/finish`, { lose_receipt: lose })
  if (lose) ElMessage.warning('已模拟回执丢失：批次滞留机内，需请求重发回执')
  await load()
}

async function tick(minutes) {
  await api.post('/sim/tick', { minutes })
  await load()
}

function toggleAuto() {
  autoTick.value = !autoTick.value
  if (autoTick.value) autoTimer = setInterval(() => tick(1), 2000)
  else clearInterval(autoTimer)
}

async function loadDemo() {
  await api.post('/demo/ab-scenario')
  ElMessage.success('已载入样例：批A（蓝）批B（浅），承诺 T+20。分别预览两种准则对比。')
  await load()
}

onMounted(load)
onBeforeUnmount(() => clearInterval(autoTimer))
</script>
