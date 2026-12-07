import type { DeepReadonly } from 'vue'
import { computed, nextTick, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { errorCode, jsonBody, request } from '../../api'
import { useSession } from '../auth/session'
import { isCollection, isCollectionVersion, type Collection } from './data'
import { validateCollectionForm } from './form'
import { validCron } from './scheduleForm'
import { newSource, sourceChanges, validateSources } from './sourceForm'
import { targetChanges, targetDrafts, targetOrder, validateTargets, type TargetDraft } from './targetForm'

export const useCollectionEditing = (original: DeepReadonly<Collection>, saved: () => void) => {
  const session = useSession()
  const route = useRoute()
  const form = reactive({ name: '', instruction: '', mode: 'ai', days: '', cron: '' })
  const targets = reactive<TargetDraft[]>([])
  const hasSchedule = ref(false)
  const collectionEnabled = ref(original.enabled)
  const wasEnabled = ref(original.enabled)
  const deleteSchedulePending = ref(false)
  const savedScheduleCron = ref('')
  const activationMissing = computed(() => {
    const missing: string[] = []
    if (!targets.some(target => !target.deletePending && target.enabled)) { missing.push('ONのウォッチ対象を1件以上登録してください。') }
    if (deleteSchedulePending.value || (!hasSchedule.value && form.cron === '')) { missing.push('生成スケジュールを登録してください。') }
    return missing
  })
  let baseline = original
  const fields = reactive({ name: '', instruction: '', days: '', cron: '' })
  const busy = ref(false)
  const uncertain = ref(false)
  const conflict = ref(false)
  const terminal = ref(false)
  const latest = shallowRef<Collection | null>(null)
  const message = ref('')
  let version = original.version
  let key = ''
  let payload = ''
  let generation = 0
  let controller: AbortController | undefined
  let timer: number | undefined
  const assign = (value: DeepReadonly<Collection>) => {
    Object.assign(form, { name: value.name, instruction: value.research_instruction, mode: value.initial_lookback_mode, days: value.initial_lookback_days === null ? '' : String(value.initial_lookback_days), cron: value.schedule?.cron_expression ?? '' })
    Object.assign(fields, { name: '', instruction: '', days: '', cron: '' })
    version = value.version
    baseline = value
    collectionEnabled.value = value.enabled
    wasEnabled.value = value.enabled
    hasSchedule.value = value.schedule !== null
    savedScheduleCron.value = value.schedule?.cron_expression ?? ''
    deleteSchedulePending.value = false
    targets.splice(0, targets.length, ...targetDrafts(value))
  }
  assign(original)
  const clear = () => {
    ++generation
    controller?.abort()
    window.clearTimeout(timer)
    Object.assign(form, { name: '', instruction: '', mode: 'ai', days: '', cron: '' })
    Object.assign(fields, { name: '', instruction: '', days: '', cron: '' })
    targets.splice(0)
    hasSchedule.value = false
    collectionEnabled.value = false
    wasEnabled.value = false
    savedScheduleCron.value = ''
    deleteSchedulePending.value = false
    version = ''; key = ''; payload = ''
    latest.value = null
    message.value = ''
    busy.value = false
    uncertain.value = false
    conflict.value = false
    terminal.value = true
  }
  const run = async (checking: boolean) => {
    if (busy.value || terminal.value || session.state.value !== 'authenticated' || (!checking && conflict.value)) {
      return
    }
    const retrying = uncertain.value
    if (!checking && !retrying && wasEnabled.value) {
      try {
        key = crypto.randomUUID()
        payload = JSON.stringify({ version, enabled: collectionEnabled.value })
      } catch {
        message.value = '保存を準備できません。詳細へ戻って再度お試しください。'
        return
      }
    }
    if (!checking && !retrying && !wasEnabled.value) {
      const bodyValid = validateCollectionForm(form, fields)
      const scheduleChanged = !deleteSchedulePending.value && form.cron !== (baseline.schedule?.cron_expression ?? '')
      fields.cron = scheduleChanged && !validCron(form.cron) ? form.cron === '' && hasSchedule.value ? '登録済みの式は空にできません。日本時間の5フィールドcron式を入力してください。' : '日本時間の5フィールドcron式を入力してください。' : ''
      const scheduleValid = !fields.cron
      const targetsValid = validateTargets(targets)
      const allSources = targets.filter(target => !target.deletePending).flatMap(target => target.sources).filter(source => !source.deletePending)
      // Legacy stored values are preserved unless the user edits that source.
      for (const source of allSources) { source.error = ''; source.errorField = '' }
      const sourcesValid = validateSources(allSources.filter(source => sourceChanges([source], baseline).length > 0))
      if (!bodyValid || !targetsValid || !sourcesValid || !scheduleValid) {
        await nextTick()
        document.getElementById(!bodyValid ? (fields.name ? 'collection-name' : fields.instruction ? 'collection-instruction' : 'collection-days') : !targetsValid ? `target-name-${targets.findIndex(target => target.error)}` : !sourcesValid ? `source-${allSources.find(source => source.error)?.errorField}-${allSources.find(source => source.error)?.key}` : 'schedule-cron')?.focus()
        return
      }
      if (collectionEnabled.value && activationMissing.value.length) {
        message.value = 'ONにする条件が不足しています。' + activationMissing.value.join(' ')
        return
      }
      const changes = targetChanges(targets, baseline)
      const deleteTargetIDs = targets.filter(target => target.deletePending && target.id !== null).map(target => target.id as string)
      if (changes.length + deleteTargetIDs.length > 20) {
        message.value = '1回に保存できる対象の追加・編集・削除は20行までです。変更を減らして保存してください。'
        return
      }
      const sources = sourceChanges(targets.filter(target => !target.deletePending).flatMap(target => target.sources), baseline)
      const deleteSourceIDs = targets.filter(target => !target.deletePending).flatMap(target => target.sources).filter(source => source.deletePending && source.id !== null).map(source => source.id as string)
      if (sources.length + deleteSourceIDs.length > 20) {
        message.value = '1回に保存できる情報源の追加・編集・削除は合計20行までです。変更を減らして保存してください。'
        return
      }
      try {
        key = crypto.randomUUID()
      } catch {
        message.value = '保存を準備できません。詳細へ戻って再度お試しください。'
        return
      }
      payload = JSON.stringify({ name: form.name, research_instruction: form.instruction, initial_lookback_mode: form.mode, initial_lookback_days: form.mode === 'days' ? Number(form.days) : null, version, ...(changes.length ? { targets: changes } : {}), ...(sources.length ? { sources } : {}), ...(scheduleChanged ? { schedule: { id: baseline.schedule?.id ?? null, cron_expression: form.cron } } : {}), target_order: targetOrder(targets), ...(deleteSourceIDs.length ? { delete_source_ids: deleteSourceIDs } : {}), ...(deleteSchedulePending.value ? { delete_schedule_id: baseline.schedule!.id } : {}), ...(deleteTargetIDs.length ? { delete_target_ids: deleteTargetIDs } : {}), ...(collectionEnabled.value !== baseline.enabled ? { enabled: collectionEnabled.value } : {}) })
      if (new TextEncoder().encode(payload).length > 1048576) {
        key = ''; payload = ''
        message.value = '保存する内容が大きすぎます。入力を減らしてください。'
        return
      }
    }
    const requestID = ++generation
    const epoch = session.epoch.value
    const path = route.path
    const active = () => requestID === generation && epoch === session.epoch.value && session.state.value === 'authenticated' && path === route.path
    const requestController = new AbortController()
    controller = requestController
    const timeout = window.setTimeout(() => requestController.abort(), 15_000)
    timer = timeout
    busy.value = true
    message.value = ''
    if (checking) {
      latest.value = null
    } else {
      uncertain.value = true
    }
    try {
      const response = await request(`/api/collections/${original.id}`, checking ? { signal: controller.signal } : { method: 'PATCH', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: payload, signal: controller.signal })
      const body = await jsonBody(response)
      if (!active()) {
        return
      }
      if (response.status === 401 && errorCode(body) === 'unauthenticated') {
        await session.expire(epoch, path)
        return
      }
      if (response.status === 404 && errorCode(body) === 'not_found') {
        terminal.value = true
        message.value = '見つかりません。詳細へ戻って確認してください。'
      } else if (checking) {
        if (response.status === 200 && isCollection(body) && body.id === original.id) {
          latest.value = body
        } else {
          message.value = '最新値を取得できません。入力は保持しています。再試行してください。'
        }
      } else if (response.status === 200 && typeof body === 'object' && body !== null && 'id' in body && body.id === original.id && 'version' in body && isCollectionVersion(body.version) && BigInt(body.version) === BigInt(version) + 1n) {
        saved()
      } else if (response.status === 409 && (errorCode(body) === 'update_conflict' || errorCode(body) === 'collection_not_stopped')) {
        conflict.value = true
        message.value = '別の更新が保存されているか、停止中ではありません。入力は保持しています。最新値を確認してください。'
      } else if (response.status === 409 && errorCode(body) === 'collection_not_ready') {
        if (!retrying) { uncertain.value = false; key = ''; payload = '' }
        message.value = retrying ? '要求が拒否されましたが、最初の保存結果は未確認です。同じ内容で再試行するか詳細で確認してください。' : 'ONのウォッチ対象と生成スケジュールが必要です。入力は保持しています。条件を確認して保存してください。'
      } else if (response.status === 409 && errorCode(body) === 'update_request_conflict') {
        terminal.value = true
        message.value = '更新要求を確認できません。詳細へ戻って保存結果を確認してください。'
      } else if ((response.status === 400 && errorCode(body) === 'invalid_request') || (response.status === 403 && errorCode(body) === 'csrf_rejected')) {
        if (!retrying) {
          uncertain.value = false
          key = ''; payload = ''
        }
        message.value = retrying ? '要求が拒否されましたが、最初の保存結果は未確認です。同じ内容で再試行するか、詳細で確認してください。' : response.status === 400 ? '入力内容と各欄の条件を確認してください。情報源URLはHTTP/HTTPSで、認証情報を含めず入力してください。日本時間の5フィールドcron式も確認してください。' : '送信元を確認できません。詳細へ戻って確認してください。'
      } else {
        message.value = '保存結果を確認できません。同じ内容で再試行してください。'
      }
    } catch {
      if (active()) {
        message.value = checking ? '最新値を取得できません。入力は保持しています。再試行してください。' : '接続できず保存結果を確認できません。同じ内容で再試行してください。'
      }
    } finally {
      window.clearTimeout(timeout)
      if (active()) {
        busy.value = false
      }
    }
  }
  const restart = () => {
    if (busy.value || terminal.value || !latest.value) {
      return
    }
    assign(latest.value)
    latest.value = null
    uncertain.value = false
    conflict.value = false
    key = ''; payload = ''
    message.value = '最新値から編集を再開しました。必要な変更を入力してください。'
  }
  watch(() => route.path, clear, { flush: 'sync' })
  watch([session.state, session.epoch], clear, { flush: 'sync' })
  onScopeDispose(clear)
  const addTarget = async () => {
    if (busy.value || uncertain.value || conflict.value || terminal.value) { return }
    if (targetChanges(targets, baseline).length + targets.filter(target => target.deletePending).length >= 20) {
      message.value = '1回に保存できる対象の追加・編集・削除は20行までです。先に保存してください。'
      return
    }
    let clientKey: string
    try {
      clientKey = crypto.randomUUID()
    } catch {
      message.value = '新しい対象を準備できません。詳細へ戻って再度お試しください。'
      return
    }
    targets.push({ id: null, clientKey, name: '', instruction: '', enabled: true, deletePending: false, error: '', sources: [] })
    await nextTick()
    document.getElementById(`target-name-${targets.length - 1}`)?.focus()
  }
  const moveTarget = async (index: number, direction: -1 | 1) => {
    if (busy.value || uncertain.value || conflict.value || terminal.value) { return }
    let next = index + direction
    while (next >= 0 && next < targets.length && targets[next]!.deletePending) { next += direction }
    if (targets[index]?.deletePending || index < 0 || index >= targets.length || next < 0 || next >= targets.length) { return }
    const [target] = targets.splice(index, 1)
    targets.splice(next, 0, target)
    await nextTick()
  }
  const toggleTarget = (index: number) => {
    if (busy.value || uncertain.value || conflict.value || terminal.value || targets[index]?.id === null || !targets[index] || targets[index].deletePending) { return }
    targets[index].enabled = !targets[index].enabled
  }
  const removeTarget = async (index: number) => {
    if (busy.value || uncertain.value || conflict.value || terminal.value || targets[index]?.id !== null) { return }
    targets.splice(index, 1)
    await nextTick()
    document.getElementById('targets-title')?.focus()
  }
  const addSource = async (index: number) => {
    const target = targets[index]
    if (busy.value || uncertain.value || conflict.value || terminal.value || !target?.id || target.deletePending) { return }
    if (sourceChanges(targets.filter(target => !target.deletePending).flatMap(item => item.sources), baseline).length + targets.filter(target => !target.deletePending).flatMap(item => item.sources).filter(source => source.deletePending).length >= 20) {
      message.value = '1回に保存できる情報源の追加・編集・削除は合計20行までです。先に保存してください。'
      return
    }
    const source = newSource(target.id)
    target.sources.push(source)
    await nextTick()
    document.getElementById(`source-name-${source.key}`)?.focus()
  }
  const removeSource = async (targetIndex: number, sourceIndex: number) => {
    const target = targets[targetIndex]
    if (busy.value || uncertain.value || conflict.value || terminal.value || target?.sources[sourceIndex]?.id !== null || target.deletePending) { return }
    target.sources.splice(sourceIndex, 1)
    await nextTick()
    document.getElementById(`sources-title-${targetIndex}`)?.focus()
  }
  const deleteSource = async (targetIndex: number, sourceIndex: number) => {
    const source = targets[targetIndex]?.sources[sourceIndex]
    if (busy.value || uncertain.value || conflict.value || terminal.value || !source || targets[targetIndex]?.deletePending) { return }
    if (source.id === null) {
      await removeSource(targetIndex, sourceIndex)
      return
    }
    const allSources = targets.filter(target => !target.deletePending).flatMap(item => item.sources)
    const projectedSources = allSources.map(item => item === source ? { ...item, deletePending: !item.deletePending } : item)
    if (sourceChanges(projectedSources, baseline).length + projectedSources.filter(item => item.deletePending).length > 20) {
      message.value = '1回に保存できる情報源の追加・編集・削除は合計20行までです。先に保存してください。'
      return
    }
    source.deletePending = !source.deletePending
    source.error = ''; source.errorField = ''
    message.value = ''
    await nextTick()
    document.getElementById(`sources-title-${targetIndex}`)?.focus()
  }
  const deleteTarget = async (index: number) => {
    const target = targets[index]
    if (busy.value || uncertain.value || conflict.value || terminal.value || !target || target.id === null) { return }
    const projected = targets.map(item => item === target ? { ...item, deletePending: !item.deletePending } : item)
    if (targetChanges(projected, baseline).length + projected.filter(item => item.deletePending).length > 20) {
      message.value = '1回に保存できる対象の追加・編集・削除は20行までです。変更を減らして保存してください。'
      return
    }
    target.deletePending = !target.deletePending
    target.error = ''
    message.value = ''
    await nextTick()
    document.getElementById('targets-title')?.focus()
  }
  const toggleScheduleDeletion = async () => {
    if (busy.value || uncertain.value || conflict.value || terminal.value || !baseline.schedule) { return }
    deleteSchedulePending.value = !deleteSchedulePending.value
    fields.cron = ''
    message.value = ''
    await nextTick()
    document.getElementById(deleteSchedulePending.value ? 'schedule-delete-undo' : 'schedule-cron')?.focus()
  }
  return { collectionEnabled, wasEnabled, activationMissing, deleteTarget, hasSchedule, savedScheduleCron, deleteSchedulePending, toggleScheduleDeletion, targets, addSource, removeSource, deleteSource, addTarget, moveTarget, toggleTarget, removeTarget, form, fields, busy, uncertain, conflict, terminal, latest, message, submit: () => run(false), checkLatest: () => run(true), restart }
}
