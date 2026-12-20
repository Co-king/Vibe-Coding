import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { PawPrint } from 'lucide-react'
import type { Profile } from './ProfileFields'

type Service = { id: number; name: string; price: string; duration_minutes: number }
type Availability = { timezone: string; opening: string | null; closing: string | null;
  windows: { start: string; end: string }[] }

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch('/api' + path, { signal })
  if (!response.ok) throw Error(response.status === 401 ? '请先登录，再填写预约。' : '资料加载失败，请重试。')
  return response.json()
}

export function BookingPage({ id }: { id: number }) {
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const [pet, setPet] = useState('')
  const service = useQuery({queryKey:['service', id], queryFn:({signal}) => read<Service>('/services/' + id, signal)})
  const profile = useQuery({queryKey:['profile'], retry:false, queryFn:({signal}) => read<Profile>('/account/profile', signal)})
  const pets = useQuery({queryKey:['pets'], enabled:!!profile.data, queryFn:({signal}) => read<{id:number; name:string}[]>('/pets', signal)})
  const slots = useQuery({queryKey:['availability', date, pet], enabled:!!date && !!pet,
    queryFn:({signal}) => read<Availability>('/availability?date=' + date + '&pet_id=' + pet, signal)})
  const offset = slots.data?.opening?.slice(-6)
  const stamp = offset && time ? date + 'T' + time + ':00' + offset : ''
  function available() {
    const start = Date.parse(stamp)
    const end = start + (service.data?.duration_minutes ?? 0) * 60000
    return start > Date.now() && slots.data?.windows.some(w => Date.parse(w.start) <= start && end <= Date.parse(w.end))
  }
  const booking = useMutation({
    mutationFn: async () => {
      if (!available()) throw Error('请选择营业时间内能完成整个项目的空闲时段。')
      const response = await fetch('/api/appointments', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({pet_id:Number(pet), service_id:id, appointment_time:stamp})})
      if (!response.ok) {
        if (response.status === 409) { void slots.refetch(); throw Error('该时段已不可预约，请重新选择。') }
        if (response.status === 401) throw Error('登录已过期，请重新登录。')
        throw Error('提交失败，请核对宠物和项目后重试。')
      }
      return response.json() as Promise<{id:number}>
    }
  })
  return <><header><PawPrint/> 爪间 <a href="/voice">返回在线预约</a></header>
    <main className="booking-page"><h1>填写预约</h1>
      {(service.isLoading || profile.isLoading) && <p role="status">正在加载预约资料…</p>}
      {service.isError && <p role="alert">{service.error.message} <button onClick={()=>service.refetch()}>重试</button></p>}
      {profile.isError && <p role="alert">{profile.error.message} <a href={'/login?booking='+id}>前往登录</a></p>}
      {booking.data ? <section className="booking-card" role="status"><h2>预约成功</h2><p>{service.data?.name} · 预约编号 {booking.data.id}，等待门店确认。</p>
        <a href="/profile">查看我的预约</a></section> : profile.data && service.data &&
      <div className="booking-layout">
      <form className="booking-card fields auth-fields" onSubmit={e=>{e.preventDefault(); booking.mutate()}}>
        <h2>预约安排</h2>
        <fieldset disabled={booking.isPending}>
          <div className="booking-pet">
          <label>选择宠物<select required value={pet} onChange={e=>setPet(e.target.value)}>
            <option value="">请选择已登记宠物</option>{pets.data?.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
          </select></label>
          {pets.isError && <button type="button" onClick={()=>pets.refetch()}>重新加载宠物</button>}
          {pets.data?.length === 0 && <p>请先登记一只宠物。</p>}
          <a href={'/profile?addPet='+id+'#account'}>添加宠物</a>
          </div>
          <div className="booking-datetime">
          <label>预约日期<input type="date" required value={date} onChange={e=>{setDate(e.target.value);setTime('');booking.reset()}}/></label>
          <label>预约开始时间<input required type="time" value={time} onChange={e=>{setTime(e.target.value);booking.reset()}}/></label>
          </div>
          {slots.isFetching && <p role="status">正在查询可预约时段…</p>}
          {slots.isError && <button type="button" onClick={()=>slots.refetch()}>重新查询营业时段</button>}
          {slots.data && <p>{slots.data.opening ? '门店营业时间 '+slots.data.opening.slice(11,16)+'–'+slots.data.closing?.slice(11,16)+'（'+slots.data.timezone+'）' : '当天休息，请选择其他日期。'}</p>}
          {time && slots.data?.opening && !available() && <p role="alert">此时段无法安排整个项目，请选择其他时间。</p>}
          <button className="primary" disabled={!pet || !available() || booking.isPending}>{booking.isPending?'正在提交…':'确认预约'}</button>
        </fieldset>
        {booking.isError && <p role="alert">{booking.error.message}</p>}
      </form>
      <section className="booking-card booking-summary">
        <h2>预约信息</h2>
        <h3>{service.data.name}</h3>
        <p>¥{service.data.price} · 大约 {service.data.duration_minutes} 分钟</p>
        <dl>
          <dt>宠物</dt><dd>{pets.data?.find(item=>String(item.id)===pet)?.name ?? '待选择'}</dd>
          <dt>预约时间</dt><dd>{[date,time].filter(Boolean).join(' ') || '待选择'}</dd>
          <dt>真实姓名</dt><dd>{profile.data.real_name}</dd>
          <dt>性别</dt><dd>{profile.data.gender}</dd>
          <dt>电话</dt><dd>{profile.data.phone}</dd>
        </dl>
        <a href="/profile">修改个人信息</a>
      </section></div>}
    </main></>
}
