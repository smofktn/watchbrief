import type { DeepReadonly } from 'vue'
import type { Collection } from './data'
import { validateCollectionForm } from './form'
import { sourceDrafts, type SourceDraft } from './sourceForm'

export type TargetDraft = { id: string | null; clientKey: string; name: string; instruction: string; enabled: boolean; deletePending: boolean; error: string; sources: SourceDraft[] }
export const targetDrafts = (collection: DeepReadonly<Collection>): TargetDraft[] => collection.targets.map(target => ({ id: target.id, clientKey: '', name: target.name, instruction: target.instruction, enabled: target.enabled, deletePending: false, error: '', sources: sourceDrafts(target) }))
export const targetChanges = (drafts: TargetDraft[], collection: DeepReadonly<Collection>) => drafts.filter(draft => !draft.deletePending).filter(draft => {
  const previous = collection.targets.find(target => target.id === draft.id)
  return !previous || previous.name !== draft.name || previous.instruction !== draft.instruction || previous.enabled !== draft.enabled
}).map(({ id, clientKey, name, instruction, enabled }) => {
  const previous = collection.targets.find(target => target.id === id)
  return { id, ...(id === null ? { client_key: clientKey } : {}), name, instruction, ...(previous && previous.enabled !== enabled ? { enabled } : {}) }
})
export const targetOrder = (drafts: TargetDraft[]) => drafts.filter(draft => !draft.deletePending).map(draft => draft.id === null
  ? { client_key: draft.clientKey }
  : { id: draft.id })
export const validateTargets = (drafts: TargetDraft[]) => {
  let valid = true
  for (const draft of drafts.filter(draft => !draft.deletePending)) {
    const fields = { name: '', instruction: '', days: '' }
    if (!validateCollectionForm({ name: draft.name, instruction: draft.instruction, mode: 'ai', days: '' }, fields)) {
      valid = false
    }
    draft.error = [fields.name, fields.instruction.replace('調査方針', '補足指示')].filter(Boolean).join(' ')
  }
  return valid
}
