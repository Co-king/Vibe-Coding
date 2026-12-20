import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarClock, CalendarX } from 'lucide-react'

const statusLabels = { pending: '待确认', confirmed: '已确认', completed: '已完成', cancelled: '已取消' }
type Appointment = {
  id: number; pet_name: string; appointment_time: string; status: keyof typeof statusLabels
  service: { name: string; price: string; duration_minutes: number }
}
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Hong_Kong', dateStyle: 'long', timeStyle: 'short', hour12: false,
})

type Action = 'reschedule' | 'cancel'

function AppointmentRow({item}: {item: Appointment}) {
  const cache = useQueryClient()
  const [edit, setEdit] = useState<{action: Action; expected: string} | null>(null)
  const [time, setTime] = useState('')
  const change = useMutation({
    mutationFn: async ({action, expected}: {action: Action; expected: string}) => {
      const response = await fetch('/api/account/appointments/' + item.id, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action, expected_time: expected,
          appointment_time: action === 'reschedule' ? time + '+08:00' : undefined}),
      })
      if (!response.ok) {
        const detail = (await response.json()).detail
        throw Error(response.status === 401 ? '登录已过期，请重新登录。' :
          typeof detail === 'string' ? detail : '保存失败，请核对时间后重试。')
      }
      return response.json() as Promise<Pick<Appointment, 'status' | 'appointment_time'>>
    },
    onSuccess: data => {
      cache.setQueryData<Appointment[]>(['appointments'], rows =>
        rows?.map(row => row.id === item.id ? {...row, ...data} : row))
      setEdit(null)
      void cache.invalidateQueries({queryKey:['availability']})
    },
    onSettled: () => cache.invalidateQueries({queryKey:['appointments']}),
  })
  function begin(action: Action) {
    change.reset()
    setEdit({action, expected:item.appointment_time})
    const hongKongTime = new Date(Date.parse(item.appointment_time) + 8 * 3600000)
    setTime(hongKongTime.toISOString().slice(0,16))
  }
  const editing = edit && edit.expected === item.appointment_time && item.status === 'pending'
  return <article className="appointment-detail">
    <div className="section-title"><h3>{item.service.name}</h3><span>{statusLabels[item.status]}</span></div>
    <p>{item.pet_name} · <time dateTime={item.appointment_time}>{dateFormat.format(new Date(item.appointment_time))}（香港时间）</time></p>
    <p>项目价格 ¥{item.service.price} · {item.service.duration_minutes} 分钟</p>
    <small>预约编号 #{item.id}</small>
    {item.status === 'confirmed' && <p>预约已确认，请联系门店改期或取消。</p>}
    {item.status === 'pending' && !editing && <div className="form-actions">
      <button className="minor" onClick={()=>begin('reschedule')}><CalendarClock size={16}/> 更改时间</button>
      <button className="minor" onClick={()=>begin('cancel')}><CalendarX size={16}/> 取消预约</button>
    </div>}
    {editing && <form className="fields" onSubmit={e=>{e.preventDefault();change.mutate(edit)}}>
      <fieldset disabled={change.isPending}>
        {edit.action === 'reschedule'
          ? <label>新的预约时间（香港时间）<input type="datetime-local" required value={time}
              onChange={e=>{setTime(e.target.value);change.reset()}}/></label>
          : <p>确认取消这笔预约？取消后，原时段将释放。</p>}
        <div className="form-actions"><button className="primary" disabled={edit.action === 'reschedule' && (!time || Date.parse(time+'+08:00') <= Date.now())}>
          {change.isPending?'正在保存…':edit.action === 'cancel'?'确认取消':'确认改期'}</button>
          <button type="button" className="minor" onClick={()=>{setEdit(null);change.reset()}}>返回</button></div>
      </fieldset>
    </form>}
    {change.isError && <p role="alert">{change.error.message}</p>}
    {change.isSuccess && <p role="status">{change.data.status === 'cancelled'?'预约已取消。':'预约时间已更新。'}</p>}
  </article>
}

export function Appointments() {
  const records = useQuery({
    queryKey: ['appointments'],
    queryFn: async ({signal}): Promise<Appointment[]> => {
      const response = await fetch('/api/account/appointments', {signal})
      if (!response.ok) throw Error('无法读取预约记录')
      return response.json()
    },
  })
  return <section className="account"><h2>我的预约</h2>
    {records.isPending && <p role="status">正在加载预约…</p>}
    {records.isError && <p role="alert">无法读取预约记录。<button onClick={() => records.refetch()}>重试</button></p>}
    {records.data?.length === 0 && <p>暂无预约记录。<a href="/voice">前往语音预约</a></p>}
    {records.data?.map(item => <AppointmentRow key={item.id} item={item}/>) }
  </section>
}
