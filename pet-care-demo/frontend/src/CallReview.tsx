import {useEffect, useRef, useState} from 'react'
import {Headphones, Star} from 'lucide-react'

const labels=['很不满意','不太满意','一般','满意','非常满意']
const praise=['听得准','回复及时','语音自然','预约省心']
const issues=['识别不准确','回复太慢','容易被打断','语音不自然','预约流程不清楚']

export function CallReview({id,close}:{id:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null)
  const [stars,setStars]=useState(0)
  const [tags,setTags]=useState<string[]>([])
  const [comment,setComment]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  useEffect(()=>{dialog.current?.showModal()},[])
  async function submit(){
    setBusy(true);setError('')
    try {
      const response=await fetch('/api/account/call-ratings/'+id,{method:'PUT',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({stars,tags,comment:comment.trim()||null})})
      if(!response.ok)throw Error(response.status===401?'登录已过期，评价尚未保存。':'评价未保存，请重试。')
      close()
    }catch(e){setError(e instanceof Error && e.name==='Error'?e.message:'网络连接失败，请重试。')}finally{setBusy(false)}
  }
  return <dialog className="call-review" ref={dialog} aria-labelledby="review-title" onCancel={e=>{e.preventDefault();if(!busy)close()}}>
    <Headphones size={24} aria-hidden="true"/><h2 id="review-title">这次语音预约体验如何？</h2>
    <form onSubmit={e=>{e.preventDefault();if(stars&&!busy)void submit()}}>
      <fieldset disabled={busy} className="review-stars"><legend>总体满意度</legend>
        {labels.map((label,i)=><label key={label}><input type="radio" name="rating" value={i+1}
          aria-label={`${i+1}星，${label}`} checked={stars===i+1} onChange={()=>{
            if((stars>=4)!==(i+1>=4))setTags([])
            setStars(i+1)
          }}/><Star size={32} fill={i<stars?'currentColor':'none'} aria-hidden="true"/></label>)}
      </fieldset>
      <p className="review-scale" aria-live="polite">{stars?labels[stars-1]:'请选择 1 至 5 星'}</p>
      {!!stars && <fieldset disabled={busy} className="review-details"><legend>{stars>=4?'哪些地方做得好？':'哪些地方可以改进？'}（选填）</legend>
        <div className="review-tags">{(stars>=4?praise:issues).map(tag=><button type="button" key={tag} aria-pressed={tags.includes(tag)}
          onClick={()=>setTags(old=>old.includes(tag)?old.filter(t=>t!==tag):[...old,tag])}>{tag}</button>)}</div>
        <label>补充意见（选填）<textarea maxLength={300} rows={3} value={comment} onChange={e=>setComment(e.target.value)}/></label>
        <small>{comment.length}/300</small>
      </fieldset>}
      {error&&<p role="alert">{error}</p>}
      <div className="form-actions"><button className="primary" disabled={busy||!stars}>{busy?'正在提交…':'提交评价'}</button>
        <button type="button" className="minor" disabled={busy} onClick={close}>暂不评价</button></div>
    </form>
  </dialog>
}
