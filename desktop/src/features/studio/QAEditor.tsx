import { Plus, X } from 'lucide-react'
import type { ShopQA } from '../../services/studio'

/** Same limits as the Core checks, for the shop Q&A and each product's own Q&A. */
export const MAX_ANSWER = 300, MAX_KEYWORDS = 6, MAX_KEYWORD = 40
export type QADraft = { id: number; keywords: string; answer: string }

let nextId = 1
export const splitKeywords = (text: string) => text.split(',').map(word => word.trim().replace(/\s+/g, ' ')).filter(Boolean)
export const qaDraft = (item?: ShopQA): QADraft => ({ id: nextId++, keywords: item ? item.keywords.join(', ') : '', answer: item ? item.answer : '' })
const blank = (item: QADraft) => !item.keywords.trim() && !item.answer.trim()
const badKeywords = (words: string[]) => words.length > MAX_KEYWORDS || words.some(word => word.length > MAX_KEYWORD)
/** A row left completely empty is dropped, not reported as an error. */
export const qaFromDrafts = (items: QADraft[]): ShopQA[] => items.filter(item => !blank(item)).map(item => ({ keywords: splitKeywords(item.keywords), answer: item.answer.trim() }))
/** Compares drafts by what would be saved. */
export const qaKey = (items: QADraft[]) => JSON.stringify(items.map(item => [splitKeywords(item.keywords), item.answer.trim()]))

/** First problem that would make the Core refuse the list, in the owner's words; '' when it can be saved. */
export function qaProblem(items: QADraft[], max: number): string {
  if (items.filter(item => !blank(item)).length > max) return `Tối đa ${max} câu hỏi đáp.`
  for (const [index, item] of items.entries()) {
    if (blank(item)) continue
    const words = splitKeywords(item.keywords), answer = item.answer.trim(), label = `Hỏi đáp câu ${index + 1}`
    if (!words.length) return `${label}: hãy nhập ít nhất một từ khóa.`
    if (words.length > MAX_KEYWORDS) return `${label}: tối đa ${MAX_KEYWORDS} từ khóa, cách nhau bằng dấu phẩy.`
    if (words.some(word => word.length > MAX_KEYWORD)) return `${label}: mỗi từ khóa tối đa ${MAX_KEYWORD} ký tự.`
    if (!answer) return `${label}: hãy nhập câu trả lời.`
    if (answer.length > MAX_ANSWER) return `${label}: câu trả lời tối đa ${MAX_ANSWER} ký tự.`
  }
  return ''
}

/** Keyword + answer rows with add/remove; the caller owns the heading and the save button. */
export function QAEditor({ items, onChange, max, disabled, keywordPlaceholder = 'kiểm hàng, được không', answerPlaceholder = 'Dạ bạn được mở hộp kiểm hàng trước khi thanh toán nha.' }: {
  items: QADraft[]; onChange: (items: QADraft[]) => void; max: number; disabled: boolean; keywordPlaceholder?: string; answerPlaceholder?: string
}) {
  const set = (id: number, patch: Partial<QADraft>) => onChange(items.map(item => item.id === id ? { ...item, ...patch } : item))
  return <>
    {!!items.length && <div className="studio-qa-list">{items.map((item, index) => <div className="studio-qa-row" key={item.id}>
      <label className="studio-field">Từ khóa câu {index + 1}<input value={item.keywords} disabled={disabled} placeholder={keywordPlaceholder} className={badKeywords(splitKeywords(item.keywords)) ? 'invalid' : ''} onChange={event => set(item.id, { keywords: event.target.value })} /></label>
      <label className="studio-field">Câu trả lời<textarea rows={2} value={item.answer} maxLength={MAX_ANSWER} disabled={disabled} placeholder={answerPlaceholder} onChange={event => set(item.id, { answer: event.target.value })} /></label>
      <button type="button" className="studio-button ghost icon-only danger" disabled={disabled} aria-label={`Xóa câu hỏi ${index + 1}`} onClick={() => onChange(items.filter(other => other.id !== item.id))}><X size={15} /></button>
    </div>)}</div>}
    <button type="button" className="studio-button ghost studio-add-row" disabled={disabled || items.length >= max} onClick={() => items.length < max && onChange([...items, qaDraft()])}><Plus size={15} />Thêm câu hỏi</button>
  </>
}
