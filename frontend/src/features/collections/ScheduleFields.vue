<script setup lang="ts">
import InputText from 'primevue/inputtext'
import Button from 'primevue/button'
defineProps<{ form: { cron: string }; fields: { cron: string }; disabled: boolean; existing: boolean; deletePending: boolean; savedCron: string }>()
const emit = defineEmits<{ toggleDelete: [] }>()
</script>
<template>
  <fieldset :disabled="disabled">
    <legend>生成スケジュール（日本時間）</legend>
    <template v-if="!deletePending">
    <label for="schedule-cron">cron式</label>
    <InputText id="schedule-cron" v-model="form.cron" :aria-invalid="Boolean(fields.cron)" aria-describedby="schedule-help schedule-error" autocomplete="off" />
    <p id="schedule-help">例：0 7 * * * は毎日7時、0 7,19 * * * は毎日7時と19時です。分・時・日・月・曜日の5欄を半角空白で区切ります。数値・*・列挙（,）・範囲（-）・間隔（*/n、範囲/n）が使えます。曜日は0/7が日曜、1が月曜です。256文字以内。祝日除外はありません。</p>
    <p v-if="existing">登録済みの式を空欄にして削除することはできません。</p>
    <p v-else>空欄のままならスケジュールを追加しません。</p>
    <p>保存してもコレクションは停止中のままで、生成は始まりません。</p>
    <p id="schedule-error" role="alert" v-if="fields.cron">{{ fields.cron }}</p>
    <Button v-if="existing" type="button" label="スケジュールを削除" @click="emit('toggleDelete')" />
    </template>
    <template v-else>
      <p>スケジュール削除予定（日本時間）：{{ savedCron }}</p>
      <p>最後の保存で削除します。現在の設定は保存完了まで変わりません。</p>
      <Button id="schedule-delete-undo" type="button" label="スケジュールの削除予定を取り消す" @click="emit('toggleDelete')" />
    </template>
  </fieldset>
</template>
