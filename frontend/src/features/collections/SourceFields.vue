<script setup lang="ts">
import Button from 'primevue/button'
import { computed } from 'vue'
import type { SourceDraft } from './sourceForm'
const props = defineProps<{ sources: SourceDraft[]; targetIndex: number; disabled: boolean }>()
const emit = defineEmits<{ add: []; remove: [index: number]; delete: [index: number] }>()
const visibleSources = computed(() => props.sources.filter(source => !source.deletePending))
</script>
<template>
  <section :aria-labelledby="`sources-title-${targetIndex}`">
    <h5 :id="`sources-title-${targetIndex}`" tabindex="-1">情報源</h5>
    <p>1回の保存で情報源の追加・編集・削除を合計20行まで行えます。URLのページ取得は行いません。</p>
    <p>URLにユーザー名・パスワードなどの認証情報を含めないでください。</p>
    <p v-if="visibleSources.length === 0">{{ sources.some(source => source.deletePending) ? '登録情報源はありません。削除予定は保存後に反映されます。' : '登録情報源はありません。' }}</p>
    <fieldset v-for="(source, index) in sources" :key="source.key" :disabled="disabled">
      <legend>情報源 {{ index + 1 }}{{ source.id === null ? '（未保存）' : source.deletePending ? '（削除予定）' : '' }}</legend>
      <template v-if="!source.deletePending">
      <label :for="`source-name-${source.key}`">表示名（必須・200文字以内）</label>
      <input :id="`source-name-${source.key}`" v-model="source.name" type="text" :aria-invalid="source.errorField === 'name'" :aria-describedby="source.error ? `source-error-${source.key}` : undefined" />
      <label :for="`source-url-${source.key}`">URL（必須・HTTP/HTTPS・2,048文字以内）</label>
      <input :id="`source-url-${source.key}`" v-model="source.url" type="text" inputmode="url" :aria-invalid="source.errorField === 'url'" :aria-describedby="source.error ? `source-error-${source.key}` : undefined" />
      <label :for="`source-instruction-${source.key}`">補足指示（任意・10,000文字以内）</label>
      <textarea :id="`source-instruction-${source.key}`" v-model="source.instruction" :aria-invalid="source.errorField === 'instruction'" :aria-describedby="source.error ? `source-error-${source.key}` : undefined" />
      <p v-if="source.error" :id="`source-error-${source.key}`" role="alert">{{ source.error }}</p>
      <Button v-if="source.id === null" type="button" label="情報源の追加を取り消す" @click="emit('remove', index)" />
      <Button v-else type="button" label="情報源を削除" @click="emit('delete', index)" />
      </template>
      <template v-else>
        <p>{{ source.name }}：{{ source.url }}</p>
        <p>保存時に削除します。現在の設定は保存完了まで変わりません。</p>
        <Button type="button" label="削除予定を取り消す" @click="emit('delete', index)" />
      </template>
    </fieldset>
    <Button type="button" label="情報源を追加" :disabled="disabled" @click="emit('add')" />
  </section>
</template>
<style scoped>
fieldset { margin-block: 1rem; min-width: 0; }
label, input, textarea { display: block; }
input, textarea { box-sizing: border-box; width: 100%; margin-block: .4rem .8rem; font: inherit; }
textarea { min-height: 6rem; }
</style>
