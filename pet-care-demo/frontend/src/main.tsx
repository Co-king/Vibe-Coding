import {createRoot} from 'react-dom/client'
import {QueryClient,QueryClientProvider,useQuery} from '@tanstack/react-query'
import {PawPrint,Clock3,RotateCw,Scissors} from 'lucide-react'
import {BookingPage} from './BookingPage'
import {VoicePanel} from './VoicePanel'
import {currentUser} from './Account'
import {ProfilePage} from './ProfilePage'
import {AuthPage} from './AuthPage'
import {Posters} from './Posters'
import {usePageUrl} from './navigation'
import './style.css'

interface Service {id:number;name:string;price:string;duration_minutes:number}
function Services(){
  const query=useQuery({queryKey:['services'],queryFn:async({signal}):Promise<Service[]>=>{
    const response=await fetch('/api/services',{signal})
    if(!response.ok)throw Error('服务目录暂不可用')
    return response.json()
  },retry:1})
  return <section><h2>宠物护理与医疗项目</h2>
    {query.isPending && <p role="status">正在加载服务…</p>}
    {query.isError && <p role="alert">服务目录暂不可用。 <button onClick={()=>query.refetch()}><RotateCw size={15}/> 重试</button></p>}
    {query.data?.length===0 && <p>暂无可预约项目</p>}
    {!!query.data?.length && <div className="service-list" role="region" aria-label="可预约项目列表" tabIndex={0}>
      {query.data.map(s=><a className="service-link" key={s.id} href={`/booking/${s.id}`}><article><Scissors size={24}/><div><h3>{s.name}</h3><small><Clock3 size={14}/> 大约 {s.duration_minutes} 分钟</small></div><strong>¥{s.price}</strong></article></a>)}
    </div>}
  </section>
}
function App(){
  const url = usePageUrl()
  const path = url.pathname.replace(/\/$/, '')
  const voice = path === '/voice'
  const booking = /^\/booking\/(\d+)$/.exec(path)
  const auth = path === '/login' || path === '/register'
  const home = !voice && !booking && !auth && path !== '/profile'
  const account = useQuery({queryKey:['account'], queryFn:({signal})=>currentUser(signal), retry:false})
  const user = account.data ?? null
  return <>{booking ? <BookingPage key={path} id={Number(booking[1])}/> :
    path === '/profile' ? <ProfilePage key={url.search}/> :
    auth ? <AuthPage key={path} register={path === '/register'}/> :
    <div className={voice ? undefined : 'home-first-screen'}><header><PawPrint/> 爪间 <span>宠物护理</span><nav aria-label="账号">{voice && <a href="/">返回首页</a>}
    {user ? <a href="/profile">个人中心</a> : <><a href="/login">登录</a><a href="/register">注册</a></>}
  </nav></header>
    {!voice && <Posters/>}
    </div>}
    {(home || voice) && (account.isPending || account.isError) && <main>
      {account.isPending && <p role="status">正在检查登录状态…</p>}
      {account.isError && <p role="alert">账号服务暂不可用。 <button onClick={()=>account.refetch()}>重试</button></p>}
    </main>}
    <VoicePanel key={user?.id} signedIn={Boolean(user)} loading={account.isPending} visible={voice} homePage={home}>
      <Services/>
    </VoicePanel>
  </>
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><App/></QueryClientProvider>)
