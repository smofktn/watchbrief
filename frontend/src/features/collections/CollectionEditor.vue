<script setup lang="ts">
import type { DeepReadonly } from 'vue'
import Button from 'primevue/button'
import CollectionFields from './CollectionFields.vue'
import ScheduleFields from './ScheduleFields.vue'
import TargetFields from './TargetFields.vue'
import type { Collection } from './data'
import { useCollectionEditing } from './useCollectionEditing'
const props = defineProps<{ collection: DeepReadonly<Collection> }>()
const emit = defineEmits<{ saved: []; cancel: [] }>()
const { collectionEnabled, wasEnabled, activationMissing, deleteTarget, hasSchedule, savedScheduleCron, deleteSchedulePending, toggleScheduleDeletion, targets, addTarget, moveTarget, toggleTarget, removeTarget, addSource, removeSource, deleteSource, form, fields, busy, uncertain, conflict, terminal, latest, message, submit, checkLatest, restart } = useCollectionEditing(props.collection, () => emit('saved'))
</script>
<template>
  <section aria-labelledby="edit-title">
    <h3 id="edit-title" tabindex="-1">コレクションの編集</h3>
    <p>名前・調査方針・初回の更新確認期間・状態と、ウォッチ対象・情報源・生成スケジュールの変更をまとめて保存します。</p>
    <form novalidate :aria-busy="busy" @submit.prevent="submit">
      <CollectionFields :form="form" :fields="fields" :disabled="busy || uncertain || conflict || terminal || wasEnabled" />
      <fieldset :disabled="busy || uncertain || conflict || terminal">
        <legend>コレクションの状態</legend>
        <label for="collection-enabled"><input id="collection-enabled" v-model="collectionEnabled" type="checkbox" :disabled="!wasEnabled && !collectionEnabled && activationMissing.length > 0" />コレクションをONにする</label>
        <p>保存する状態：{{ collectionEnabled ? 'ON' : 'OFF' }}</p>
        <p v-if="wasEnabled">現在はONです。まずOFFを保存してから設定を編集してください。</p>
        <ul v-if="!wasEnabled && activationMissing.length"><li v-for="reason in activationMissing" :key="reason">{{ reason }}</li></ul>
      </fieldset>
      <TargetFields :targets="targets" :disabled="busy || uncertain || conflict || terminal || wasEnabled" @add="addTarget" @remove="removeTarget" @delete="deleteTarget" @move="moveTarget" @toggle="toggleTarget" @add-source="addSource" @remove-source="removeSource" @delete-source="deleteSource" />
      <ScheduleFields :form="form" :fields="fields" :disabled="busy || uncertain || conflict || terminal || wasEnabled" :existing="hasSchedule" :saved-cron="savedScheduleCron" :delete-pending="deleteSchedulePending" @toggle-delete="toggleScheduleDeletion" />
      <p v-if="message" role="alert">{{ message }}</p>
      <p v-if="busy" role="status">結果を確認しています。</p>
      <Button type="submit" :label="uncertain ? '同じ内容で再試行' : '保存'" :disabled="busy || conflict || terminal" />
      <Button v-if="conflict && !terminal" label="最新値を確認" :disabled="busy" @click="checkLatest" />
      <section v-if="latest" aria-labelledby="latest-title" class="latest-settings">
        <h4 id="latest-title">最新の保存値</h4>
        <p>名前：{{ latest.name }}</p>
        <p>調査方針：{{ latest.research_instruction || '未設定' }}</p>
        <p>初回の更新確認：{{ latest.initial_lookback_mode === 'ai' ? 'AIに任せる' : `${latest.initial_lookback_days}日前から` }}</p>
        <p>生成予定（日本時間）：{{ latest.schedule?.cron_expression ?? '未設定' }}</p>
        <section aria-label="最新のウォッチ対象">
          <p v-if="latest.targets.length === 0">ウォッチ対象はありません。</p>
          <div v-for="target in latest.targets" :key="target.id"><p>{{ target.name }}（{{ target.enabled ? 'ON' : 'OFF' }}）</p><p>{{ target.instruction || '補足指示なし' }}</p><ul><li v-for="source in target.sources" :key="source.id">{{ source.name }}：{{ source.url }}<p>{{ source.instruction }}</p></li></ul></div>
        </section>
        <p>状態：{{ latest.enabled ? 'ON' : 'OFF' }}</p><p v-if="latest.enabled">現在はONです。編集し直した後は、まずOFFだけを保存できます。</p>
        <p v-else>下書きと見比べてください。「最新値で編集し直す」で状態・本体・対象・情報源・Scheduleの入力欄を最新値に置き換え、未保存の新規対象・情報源・Scheduleも破棄します。</p>
        <Button label="最新値で編集し直す" :disabled="busy || terminal" @click="restart" />
      </section>
      <Button label="詳細へ戻る" @click="emit('cancel')" />
    </form>
  </section>
</template>
