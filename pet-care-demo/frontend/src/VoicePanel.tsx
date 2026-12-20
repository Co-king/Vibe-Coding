import {useEffect,useRef,useState,type ReactNode} from 'react'
import {PipecatClient} from '@pipecat-ai/client-js'
import {PipecatClientAudio,PipecatClientProvider} from '@pipecat-ai/client-react'
import {SmallWebRTCTransport} from '@pipecat-ai/small-webrtc-transport'
import {Button} from '@pipecat-ai/voice-ui-kit'
import {useQueryClient} from '@tanstack/react-query'
import {Mic,PhoneOff,X,AudioLines,CalendarCheck} from 'lucide-react'

import {CallReview} from './CallReview'
import {navigate} from './navigation'

type Line={who:'你'|'助手';text:string}
type Phase='idle'|'connecting'|'live'|'ending'
export function VoicePanel({signedIn,loading,visible,homePage,children}:{
  signedIn:boolean;loading:boolean;visible:boolean;homePage:boolean;children:ReactNode
}){
  const query=useQueryClient()
  const [client,setClient]=useState<PipecatClient|null>(null)
  const active=useRef<PipecatClient|null>(null)
  const connecting=useRef<AbortController|null>(null)
  const reviewLookup=useRef<AbortController|null>(null)
  const [phase,setPhase]=useState<Phase>('idle')
  const [lines,setLines]=useState<Line[]>([])
  const [interim,setInterim]=useState('')
  const [error,setError]=useState('')
  const [receipt,setReceipt]=useState<number|null>(null)
  const [review,setReview]=useState<{id:string;home:boolean}|null>(null)
  const finish=useRef<()=>void>(()=>{})
  const log=useRef<HTMLDivElement>(null)
  const lastUserLine=useRef('')
  useEffect(()=>{if(log.current)log.current.scrollTop=log.current.scrollHeight},[lines,interim,visible])
  useEffect(()=>()=>{
    connecting.current?.abort()
    reviewLookup.current?.abort()
    reviewLookup.current=null
    const c=active.current
    active.current=null
    void c?.disconnect().catch(()=>{})
  },[])

  async function start(){
    if(active.current || connecting.current || !signedIn)return
    setPhase('connecting');setError('');setReceipt(null);setLines([]);setInterim('');lastUserLine.current=''
    const request=new AbortController()
    connecting.current=request
    let token:string
    try {
      const response=await fetch('/api/auth/voice-token',{method:'POST',signal:request.signal})
      if(!response.ok)throw Error(response.status===401?'请重新登录后开始预约。':'暂时无法连接语音服务。')
      token=(await response.json()).token
      if(request.signal.aborted)return
    } catch (reason) {
      if(!request.signal.aborted){
        setError(reason instanceof Error ? reason.message : '暂时无法连接语音服务。')
        setPhase('idle')
      }
      return
    } finally {if(connecting.current===request)connecting.current=null}
    const seen=new Set<number>()
    let newReply=true
    const current=()=>active.current===c
    function assistant(text:string){
      if(!current()||!text)return
      const startOfReply=newReply
      newReply=false
      setLines(old=>!startOfReply&&old.at(-1)?.who==='助手'
        ? [...old.slice(0,-1),{who:'助手',text:old.at(-1)!.text+text}]
        : [...old,{who:'助手',text}])
    }
    let call:{id:string;reviewAt:number}|null=null
    let home=false
    async function ended(){
      if(!current())return
      active.current=null;setClient(null);setInterim('')
      let eligible=seen.size>0
      if(call && !eligible){
        setPhase('ending')
        const lookup=new AbortController()
        reviewLookup.current=lookup
        const timeout=window.setTimeout(()=>lookup.abort(),3000)
        const elapsed=performance.now()>call.reviewAt
        try{
          const result=await fetch(`/api/offer/${call.id}/review`,{
            headers:{Authorization:`Bearer ${token}`},signal:lookup.signal,cache:'no-store',
          })
          eligible=result.ok?(await result.json()).eligible===true:elapsed
        }catch{eligible=elapsed}
        finally{window.clearTimeout(timeout)}
        if(reviewLookup.current!==lookup)return
        reviewLookup.current=null
      }
      setPhase('idle')
      if(call && eligible)setReview({id:call.id,home})
      else if(home && /^\/voice\/?$/.test(location.pathname))navigate('/',true)
    }
    finish.current=ended
    const c:PipecatClient=new PipecatClient({
      transport:new SmallWebRTCTransport({webrtcRequestParams:{
        endpoint:new URL('/api/offer',location.origin).href,
        headers:new Headers({Authorization:`Bearer ${token}`}),
      }}),
      enableMic:true,enableCam:false,callbacks:{
        onBotReady:()=>{if(current())setPhase('live')},
        onDisconnected:ended,
        onTrackStarted:(track,participant)=>{
          if(!participant?.local||track.kind!=='audio')return
          const supported=navigator.mediaDevices.getSupportedConstraints()
          void track.applyConstraints({
            ...(supported.echoCancellation && {echoCancellation:true}),
            ...(supported.noiseSuppression && {noiseSuppression:true}),
            ...(supported.autoGainControl && {autoGainControl:true}),
          }).catch(()=>{})
        },
        onUserTranscript:data=>{
          if(!current()||!data.text)return
          setError('')
          if(!data.final){setInterim(data.text);return}
          setInterim('')
          if(data.text.trim()===lastUserLine.current)return
          lastUserLine.current=data.text.trim()
          setLines(old=>[...old,{who:'你',text:data.text}])
        },
        onBotLlmStarted:()=>{newReply=true},
        onBotLlmText:data=>assistant(data.text),
        onServerMessage:data=>{
          if(current() && data?.type==='call.started' && typeof data.id==='string' && Number.isFinite(data.reviewAfterMs)){
            call ??= {id:data.id,reviewAt:performance.now()+data.reviewAfterMs}
          }
          if(current() && data?.type==='call.idle-ended'){
            home=true
            return
          }
          if(current() && data?.type==='call.error' && data.code==='model_quota_exhausted'){
            setError('语音助手暂时无法使用，模型额度已用尽，请联系管理员充值或关闭免费额度限制。')
            ended()
            void c.disconnect().catch(()=>{})
            return
          }
          if(current()&&data?.type==='caption.assistant'&&typeof data.text==='string'){
            newReply=true
            assistant(data.text)
          }
          if(current()&&data?.type==='pet.updated'){
            void query.invalidateQueries({queryKey:['pets']})
            void query.invalidateQueries({queryKey:['appointments']})
          }
          if(current()&&data?.type==='appointment.updated')void query.invalidateQueries({queryKey:['appointments']})
          if(current()&&data?.type==='appointment.created'&&data.status==='pending'&&Number.isInteger(data.id)&&!seen.has(data.id)){
            seen.add(data.id);setReceipt(data.id)
            void query.invalidateQueries({queryKey:['appointments']})
          }
        },
        onError:({data})=>{
          if(!current())return
          const detail=data as {error?:unknown;fatal?:unknown}|null
          if(detail?.fatal===true){
            setError(typeof detail.error==='string'&&detail.error.startsWith('Fun-ASR')
              ? '语音识别连接已断开，请重新开始。' : '通话已中断，请重新开始。')
            ended()
            void c.disconnect().catch(()=>{})
          }else{
            setError('刚才的语音回复未完成，可以继续说话。')
          }
        }
      }
    })
    active.current=c;setClient(c)
    try{await c.connect()}catch{
      if(current())setError('连接失败，请检查麦克风权限和语音服务。')
      try{await c.disconnect()}finally{ended()}
    }
  }
  async function end(){
    if(connecting.current){connecting.current.abort();connecting.current=null;setPhase('idle');return}
    const c=active.current
    if(!c)return
    setPhase('ending')
    try{await c.disconnect()}finally{if(active.current===c)finish.current()}
  }
  const status={idle:'尚未连接',connecting:'正在连接…',live:'通话中',ending:'正在结束…'}[phase]
  return <>
    {client&&<PipecatClientProvider client={client}><PipecatClientAudio/></PipecatClientProvider>}
    {visible && <main><div className="columns" id="booking">{children}
    {!loading && <section className="voice" id="voice-panel"><div className="section-title"><h2>语音预约</h2><AudioLines/></div>
    <p className="state">{status}</p>
    {!signedIn ? <a className="call" href="/login"><Mic size={18}/>登录后开始语音预约</a> :
    <Button className="call" disabled={phase==='ending'} onClick={phase==='idle'?start:end}>
      {phase==='idle'?<Mic size={18}/>:<PhoneOff size={18}/>}
      {phase==='idle'?'点击开始语音预约':phase==='connecting'?'取消连接':'结束通话'}
    </Button>}
    {signedIn&&<small>创建预约或通话超过 2 分钟时，门店会保存本次通话录音。</small>}
    {error&&<p role="alert">{error}</p>}
    <h3 className="captions">实时字幕</h3>
    <div className="log" role="log" aria-label="实时字幕记录" tabIndex={0} ref={log}>
      {lines.length===0&&!interim&&<p>对话开始后，字幕将在这里显示。</p>}
      {lines.map((l,i)=><p key={i}><b>{l.who}</b>{l.text}</p>)}
      {interim&&<p><b>你</b>{interim}</p>}
    </div>
    {receipt!==null&&<aside role="status"><div><strong>预约成功</strong><p>预约编号 {receipt} · 待确认</p></div><button aria-label="关闭提示" onClick={()=>setReceipt(null)}><X size={18}/></button></aside>}
    </section>}</div></main>}
    {!visible && phase!=='idle' && <a className="voice-float" href="/voice#voice-panel"
      aria-label={status+'，返回语音预约'}><AudioLines size={20} aria-hidden="true"/>{status} · 返回预约</a>}
    {homePage && phase==='idle' && <a className="voice-float" href="/voice"><CalendarCheck size={20} aria-hidden="true"/>在线预约</a>}
    {review && <CallReview id={review.id} close={()=>{
      setReview(null)
      if(review.home && /^\/voice\/?$/.test(location.pathname))navigate('/',true)
    }}/>}
  </>
}
