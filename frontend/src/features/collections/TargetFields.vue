<script setup lang="ts">
import Button from 'primevue/button'
import SourceFields from './SourceFields.vue'
import type { TargetDraft } from './targetForm'
defineProps<{ targets: TargetDraft[]; disabled: boolean }>()
const emit = defineEmits<{ add: []; delete: [index: number]; remove: [index: number]; move: [index: number, direction: -1 | 1]; toggle: [index: number]; addSource: [index: number]; removeSource: [targetIndex: number, sourceIndex: number]; deleteSource: [targetIndex: number, sourceIndex: number] }>()
</script>
<template>
  <section aria-labelledby="targets-title">
    <h4 id="targets-title" tabindex="-1">ウォッチ対象</h4>
    <p>新しい対象はONで保存します。コレクションの状態も最後の保存で反映します。</p>
    <p>1回に保存できる対象の追加・編集・削除は20行までです。</p>
    <p v-if="targets.every(target => target.deletePending)">{{ targets.length ? 'ウォッチ対象はありません。削除予定は保存後に反映されます。' : 'ウォッチ対象はありません。' }}</p>
    <fieldset v-for="(target, index) in targets" :key="target.id ?? target.clientKey" :disabled="disabled">
      <legend>対象 {{ index + 1 }}{{ target.id === null ? '（未保存）' : target.deletePending ? '（削除予定）' : '' }}</legend>
      <template v-if="!target.deletePending">
      <Button type="button" :label="`対象 ${index + 1}を上へ`" :disabled="disabled || targets.slice(0, index).every(item => item.deletePending)" @click="emit('move', index, -1)" />
      <Button type="button" :label="`対象 ${index + 1}を下へ`" :disabled="disabled || targets.slice(index + 1).every(item => item.deletePending)" @click="emit('move', index, 1)" />
      <p>保存する状態：{{ target.enabled ? 'ON' : 'OFF' }}{{ target.id === null ? '（保存後もON）' : '' }}</p>
      <Button v-if="target.id !== null" type="button" :label="target.enabled ? `対象 ${index + 1}をOFFにする` : `対象 ${index + 1}をONにする`" :disabled="disabled" @click="emit('toggle', index)" />
      <label :for="`target-name-${index}`">対象名（必須・200文字以内）</label>
      <input :id="`target-name-${index}`" v-model="target.name" type="text" :aria-invalid="!!target.error" :aria-describedby="target.error ? `target-error-${index}` : undefined" />
      <label :for="`target-instruction-${index}`">補足指示（任意・10,000文字以内）</label>
      <textarea :id="`target-instruction-${index}`" v-model="target.instruction" :aria-invalid="!!target.error" :aria-describedby="target.error ? `target-error-${index}` : undefined" />
      <p v-if="target.error" :id="`target-error-${index}`" role="alert">{{ target.error }}</p>
      <SourceFields v-if="target.id !== null" :sources="target.sources" :target-index="index" :disabled="disabled" @add="emit('addSource', index)" @remove="emit('removeSource', index, $event)" @delete="emit('deleteSource', index, $event)" />
      <p v-else>対象を保存してから情報源を追加してください。</p>
      <Button v-if="target.id === null" type="button" label="追加を取り消す" @click="emit('remove', index)" />
      <Button v-else type="button" label="対象を削除" @click="emit('delete', index)" />
      </template>
      <template v-else>
        <p>{{ target.name }}（配下の情報源 {{ target.sources.filter(source => source.id !== null).length }}件）</p>
        <p>最後の保存で対象と配下の情報源を削除します。現在の設定は保存完了まで変わりません。</p>
        <Button type="button" label="対象の削除予定を取り消す" @click="emit('delete', index)" />
      </template>
    </fieldset>
    <Button type="button" label="対象を追加" :disabled="disabled" @click="emit('add')" />
  </section>
</template>
<style scoped>
fieldset { margin-block: 1rem; min-width: 0; }
label, input, textarea { display: block; }
input, textarea { box-sizing: border-box; width: 100%; margin-block: .4rem .8rem; font: inherit; }
textarea { min-height: 6rem; }
</style>
