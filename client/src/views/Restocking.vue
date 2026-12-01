<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

const BUDGET_MAX = 500000
const BUDGET_STEP = 5000

const budget = ref(100000)
const rows = ref([])
const loading = ref(true)
const error = ref(null)

const submitting = ref(false)
const orderError = ref(null)
const confirmation = ref(null)

const money = (v) => formatCurrency(v, currentCurrency.value)
const moneyExact = (v) => formatCurrencyWithDecimals(v, currentCurrency.value, 2)

// Server-driven rows plus local, editable state (include flag, quantity)
const loadRecommendations = async () => {
  // Sequence token so a slow earlier response cannot overwrite a newer one
  const seq = ++requestSeq
  loading.value = true
  error.value = null
  try {
    const data = await api.getRestockingRecommendations(budget.value)
    if (seq !== requestSeq) return
    rows.value = (data.items || []).map(item => ({
      ...item,
      include: true,
      quantity: item.recommended_quantity
    }))
  } catch (err) {
    if (seq !== requestSeq) return
    error.value = t('restocking.loadError')
    rows.value = []
    console.error('Recommendations error:', err)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}
let requestSeq = 0

// Debounce so dragging the slider doesn't fire a request per step
let debounceTimer = null
watch(budget, () => {
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(loadRecommendations, 300)
})

// Clamp typed values: empty/NaN -> 0, and never above the shortfall
const onQuantityInput = (row, event) => {
  const parsed = Math.floor(Number(event.target.value))
  const clamped = Number.isFinite(parsed) ? Math.min(Math.max(parsed, 0), row.shortfall) : 0
  row.quantity = clamped
  event.target.value = clamped
}

const lineTotal = (row) => (row.include ? row.quantity * row.unit_cost : 0)

const selectedRows = computed(() => rows.value.filter(r => r.include && r.quantity > 0))
const selectedTotal = computed(() => selectedRows.value.reduce((sum, r) => sum + r.quantity * r.unit_cost, 0))
const remaining = computed(() => budget.value - selectedTotal.value)
// Small epsilon avoids float rounding flagging an exactly-on-budget order
const overBudget = computed(() => selectedTotal.value > budget.value + 0.005)
const canSubmit = computed(() => selectedRows.value.length > 0 && !overBudget.value && !submitting.value)

const placeOrder = async () => {
  if (!canSubmit.value) return
  submitting.value = true
  orderError.value = null
  confirmation.value = null
  try {
    confirmation.value = await api.createRestockingOrder(
      selectedRows.value.map(r => ({ sku: r.sku, quantity: r.quantity }))
    )
  } catch (err) {
    orderError.value = t('restocking.orderError')
    console.error('Place order error:', err)
  } finally {
    submitting.value = false
  }
}

const formatDate = (value) => {
  const d = new Date(value)
  if (isNaN(d.getTime())) return value
  return d.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
    year: 'numeric', month: 'short', day: 'numeric'
  })
}

onMounted(loadRecommendations)
onBeforeUnmount(() => clearTimeout(debounceTimer))
</script>

<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div class="card budget-card">
      <div class="budget-label">{{ t('restocking.budget') }}</div>
      <div class="budget-readout">{{ money(budget) }}</div>
      <input
        v-model.number="budget"
        type="range"
        class="budget-slider"
        min="0"
        :max="BUDGET_MAX"
        :step="BUDGET_STEP"
        :aria-label="t('restocking.budget')"
      />
      <div class="budget-scale">
        <span>{{ money(0) }}</span>
        <span>{{ money(BUDGET_MAX) }}</span>
      </div>
    </div>

    <div class="stats-grid">
      <div class="stat-card info">
        <div class="stat-label">{{ t('restocking.budget') }}</div>
        <div class="stat-value">{{ money(budget) }}</div>
      </div>
      <div :class="['stat-card', overBudget ? 'danger' : 'success']">
        <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
        <div class="stat-value">{{ money(selectedTotal) }}</div>
      </div>
      <div :class="['stat-card', overBudget ? 'danger' : '']">
        <div class="stat-label">{{ t('restocking.remaining') }}</div>
        <div class="stat-value">{{ money(remaining) }}</div>
      </div>
    </div>

    <div v-if="overBudget" class="error" role="alert">
      {{ t('restocking.overBudget', { amount: money(-remaining) }) }}
    </div>

    <div v-if="confirmation" class="confirmation" role="status">
      <h3>{{ t('restocking.confirmation.title') }}</h3>
      <dl>
        <div>
          <dt>{{ t('restocking.confirmation.orderNumber') }}</dt>
          <dd>{{ confirmation.order_number }}</dd>
        </div>
        <div>
          <dt>{{ t('restocking.confirmation.total') }}</dt>
          <dd>{{ moneyExact(confirmation.total_cost) }}</dd>
        </div>
        <div>
          <dt>{{ t('restocking.confirmation.leadTime') }}</dt>
          <dd>{{ t('restocking.days', { count: confirmation.lead_time_days }) }}</dd>
        </div>
        <div>
          <dt>{{ t('restocking.confirmation.expectedDelivery') }}</dt>
          <dd>{{ formatDate(confirmation.expected_delivery) }}</dd>
        </div>
      </dl>
      <div class="confirmation-actions">
        <router-link to="/orders" class="btn btn-primary">{{ t('restocking.confirmation.viewOrders') }}</router-link>
        <button type="button" class="btn btn-secondary" @click="confirmation = null">
          {{ t('restocking.confirmation.dismiss') }}
        </button>
      </div>
    </div>

    <div v-if="orderError" class="error" role="alert">{{ orderError }}</div>

    <div class="card">
      <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
      <div v-else-if="error" class="error">{{ error }}</div>
      <div v-else-if="rows.length === 0" class="empty-state">
        {{ t('restocking.empty') }}
      </div>
      <template v-else>
        <div class="table-container">
          <table class="restock-table">
            <thead>
              <tr>
                <th class="col-check">{{ t('restocking.table.include') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.onHand') }}</th>
                <th class="num">{{ t('restocking.table.forecast') }}</th>
                <th class="num">{{ t('restocking.table.shortfall') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.sku" :class="{ excluded: !row.include }">
                <td class="col-check">
                  <input
                    v-model="row.include"
                    type="checkbox"
                    :aria-label="`${t('restocking.table.include')} ${row.sku}`"
                  />
                </td>
                <td>
                  <div class="item-name">{{ translateProductName(row.name) }}</div>
                  <div class="item-sku">{{ row.sku }}</div>
                </td>
                <td>
                  <span :class="['badge', row.trend]">{{ t(`trends.${row.trend}`) }}</span>
                </td>
                <td class="num">{{ row.quantity_on_hand.toLocaleString() }}</td>
                <td class="num">{{ row.forecasted_demand.toLocaleString() }}</td>
                <td class="num">{{ row.shortfall.toLocaleString() }}</td>
                <td class="num">{{ moneyExact(row.unit_cost) }}</td>
                <td class="num">
                  <input
                    :value="row.quantity"
                    type="number"
                    class="qty-input"
                    min="0"
                    :max="row.shortfall"
                    step="1"
                    :disabled="!row.include"
                    :aria-label="`${t('restocking.table.quantity')} ${row.sku}`"
                    @input="onQuantityInput(row, $event)"
                  />
                </td>
                <td class="num"><strong>{{ moneyExact(lineTotal(row)) }}</strong></td>
                <td class="num">{{ t('restocking.days', { count: row.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="actions">
          <button type="button" class="btn btn-primary" :disabled="!canSubmit" @click="placeOrder">
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.budget-card {
  text-align: center;
}

.budget-label {
  color: #64748b;
  font-size: 0.875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.budget-readout {
  font-size: 3rem;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.025em;
  margin: 0.25rem 0 1rem;
}

.budget-slider {
  width: 100%;
  max-width: 720px;
  accent-color: #2563eb;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  max-width: 720px;
  margin: 0.25rem auto 0;
  color: #64748b;
  font-size: 0.813rem;
}

.num {
  text-align: right;
}

.col-check {
  width: 70px;
  text-align: center;
}

.item-name {
  font-weight: 500;
  color: #0f172a;
}

.item-sku {
  font-size: 0.75rem;
  color: #64748b;
}

tr.excluded td {
  color: #94a3b8;
}

.qty-input {
  width: 90px;
  padding: 0.25rem 0.5rem;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  text-align: right;
  font-size: 0.875rem;
  color: #0f172a;
}

.qty-input:disabled {
  background: #f1f5f9;
  color: #94a3b8;
}

.empty-state {
  text-align: center;
  padding: 3rem;
  color: #64748b;
  font-size: 0.938rem;
}

.actions {
  display: flex;
  justify-content: flex-end;
  padding-top: 1rem;
  border-top: 1px solid #e2e8f0;
  margin-top: 0.5rem;
}

.btn {
  display: inline-block;
  padding: 0.625rem 1.25rem;
  border-radius: 6px;
  border: 1px solid transparent;
  font-size: 0.938rem;
  font-weight: 600;
  cursor: pointer;
  text-decoration: none;
}

.btn-primary {
  background: #2563eb;
  color: #fff;
}

.btn-primary:hover:not(:disabled) {
  background: #1d4ed8;
}

.btn-primary:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.btn-secondary {
  background: #fff;
  color: #475569;
  border-color: #cbd5e1;
}

.btn-secondary:hover {
  background: #f1f5f9;
}

.confirmation {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  border-radius: 10px;
  padding: 1.25rem;
  margin-bottom: 1.25rem;
}

.confirmation h3 {
  color: #065f46;
  font-size: 1.125rem;
  margin-bottom: 0.75rem;
}

.confirmation dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0.75rem;
  margin-bottom: 1rem;
}

.confirmation dt {
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #475569;
}

.confirmation dd {
  font-size: 1rem;
  font-weight: 600;
  color: #0f172a;
}

.confirmation-actions {
  display: flex;
  gap: 0.75rem;
}
</style>
