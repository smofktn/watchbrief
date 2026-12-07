<script setup lang="ts">
import { nextTick, onScopeDispose, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import { errorCode, jsonBody, request } from '../../api'
import { useSession } from '../auth/session'
const props = defineProps<{ id: string; version: string }>()
const emit = defineEmits<{ reload: [] }>()
const session = useSession()
const route = useRoute()
const router = useRouter()
const dialog = ref<HTMLDialogElement>()
const trigger = ref<HTMLElement>()
const opened = ref(false)
const busy = ref(false)
const uncertain = ref(false)
const terminal = ref(false)
const message = ref('')
let key = ''
let payload = ''
let generation = 0
let controller: AbortController | undefined
let timer: number | undefined
const clear = () => {
  ++generation
  controller?.abort()
  window.clearTimeout(timer)
  dialog.value?.close()
  opened.value = false; busy.value = false; uncertain.value = false; terminal.value = false
  key = ''; payload = ''; message.value = ''
}
const open = async (event: Event) => {
  if (busy.value || session.state.value !== 'authenticated') { return }
  trigger.value = event.currentTarget as HTMLElement
  opened.value = true
  await nextTick()
  dialog.value?.showModal()
}
const close = () => {
  if (busy.value) { return }
  const reload = uncertain.value || terminal.value
  clear()
  trigger.value?.focus()
  if (reload) { emit('reload') }
}
const cancel = (event: Event) => {
  event.preventDefault()
  close()
}
const remove = async () => {
  if (busy.value || terminal.value || !opened.value || session.state.value !== 'authenticated') { return }
  if (!uncertain.value) {
    try {
      key = crypto.randomUUID()
      payload = JSON.stringify({ version: props.version })
    } catch {
      message.value = '削除を準備できません。閉じて再度お試しください。'
      return
    }
  }
  const run = ++generation
  const epoch = session.epoch.value
  const path = route.path
  const active = () => run === generation && epoch === session.epoch.value && path === route.path && session.state.value === 'authenticated'
  controller = new AbortController()
  const timeout = window.setTimeout(() => controller?.abort(), 15000)
  timer = timeout
  busy.value = true; uncertain.value = true; message.value = ''
  try {
    const response = await request(`/api/collections/${props.id}`, { method: 'DELETE', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: payload, signal: controller.signal })
    const body = response.status === 204 ? await response.text() : await jsonBody(response)
    if (!active()) { return }
    if (response.status === 401 && errorCode(body) === 'unauthenticated') {
      await session.expire(epoch, path)
    } else if (response.status === 204 && body === '') {
      clear()
      await router.replace('/collections')
    } else if (response.status === 404 && errorCode(body) === 'not_found') {
      terminal.value = true; uncertain.value = false
      message.value = '見つかりません。一覧へ戻るか、閉じて最新の設定を確認してください。'
    } else if (response.status === 409 && errorCode(body) === 'delete_conflict') {
      terminal.value = true; uncertain.value = false
      message.value = '別の更新が保存されています。閉じて最新値を確認し、削除をやり直してください。'
    } else if (response.status === 409 && errorCode(body) === 'collection_has_active_jobs') {
      terminal.value = true; uncertain.value = false
      message.value = '待機中または実行中の生成があります。閉じて、生成完了後に再度削除してください。'
    } else if ((response.status === 409 && errorCode(body) === 'delete_request_conflict') || response.status === 400 || response.status === 403) {
      terminal.value = true
      message.value = '削除要求を確認できません。閉じて最新の設定を確認してください。'
    } else {
      message.value = '削除結果を確認できません。同じ要求で再試行してください。'
    }
  } catch {
    if (active()) { message.value = '接続できず削除結果を確認できません。同じ要求で再試行してください。' }
  } finally {
    window.clearTimeout(timeout)
    if (active()) { busy.value = false }
  }
}
watch(() => route.path, clear, { flush: 'sync' })
watch([session.state, session.epoch], clear, { flush: 'sync' })
onScopeDispose(clear)
</script>

<template>
  <Button id="collection-delete" label="コレクションを削除" @click="open" />
  <dialog v-if="opened" ref="dialog" aria-labelledby="delete-title" aria-describedby="delete-description" @cancel="cancel">
    <h3 id="delete-title">コレクションを削除しますか？</h3>
    <p id="delete-description">現在の設定・ウォッチ対象・情報源・生成スケジュールを削除します。完了済みの生成履歴と保存済みレポートは残ります。</p>
    <p v-if="busy" role="status">削除結果を確認しています。</p>
    <p v-if="message" role="alert">{{ message }}</p>
    <p v-if="uncertain && !busy">結果は未確認です。閉じる操作で削除を取り消すことはできません。</p>
    <Button :label="uncertain || terminal ? '閉じて最新値を確認' : '削除をやめる'" :disabled="busy" autofocus @click="close" />
    <Button v-if="!terminal" :label="uncertain ? '同じ削除要求で再試行' : '削除する'" :disabled="busy" @click="remove" />
    <RouterLink v-if="terminal && !busy" to="/collections">一覧へ戻る</RouterLink>
  </dialog>
</template>

<style scoped>
dialog { max-width: min(32rem, calc(100vw - 2rem)); border: 1px solid #64748b; border-radius: .5rem; padding: 1.25rem; }
dialog::backdrop { background: rgb(0 0 0 / 40%); }
</style>
