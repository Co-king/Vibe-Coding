import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Account, SignOutButton } from './Account'
import { Appointments } from './Appointments'
import { ArrowLeft, PawPrint } from 'lucide-react'
import { ProfileFields, type Profile } from './ProfileFields'

export function ProfilePage() {
  const cache = useQueryClient()
  const profile = useQuery({ queryKey: ['profile'], retry: false,
    queryFn: async ({signal}): Promise<Profile | null> => {
      const res = await fetch('/api/account/profile', {signal})
      if (res.status === 401) return null
      if (!res.ok) throw Error('暂时无法读取个人信息')
      return res.json()
    } })
  const save = useMutation({
    mutationFn: async (form: FormData): Promise<Profile> => {
      const res = await fetch('/api/account/profile', {method: 'PUT',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(Object.fromEntries(form))})
      if (!res.ok) throw Error(res.status === 409 ? '该用户名已被使用。' :
        res.status === 401 ? '登录已过期，请重新登录。' : '保存失败，请核对资料后重试。')
      return res.json()
    }, onSuccess: data => {cache.setQueryData(['profile'], data); void cache.invalidateQueries({queryKey:['account']})}
  })
  return <><header><PawPrint/> 爪间 <a href="/"><ArrowLeft size={16}/> 返回首页</a></header>
    <main className="profile-page">
      <div className="profile-heading"><h1>个人中心</h1>{profile.data && <SignOutButton/>}</div>
      {profile.isPending && <p role="status">正在加载个人信息…</p>}
      {profile.isError && <p role="alert">无法读取资料。<button onClick={() => profile.refetch()}>重试</button></p>}
      {profile.data === null && <a href="/login">请先登录</a>}
      {profile.data && <div className="profile-sections"><section><h2>个人资料</h2><form className="fields auth-fields" onChange={() => save.reset()}
        onSubmit={e => {e.preventDefault(); save.mutate(new FormData(e.currentTarget))}}>
        <fieldset disabled={save.isPending}><ProfileFields profile={profile.data}/></fieldset>
        {save.isSuccess && <p role="status">个人信息已保存。</p>}
        {save.isError && <p role="alert">{save.error.message} {<a href="/login">前往登录</a>}</p>}
        <button className="primary" disabled={save.isPending}>{save.isPending ? '正在保存…' : '保存修改'}</button>
      </form></section><Account/><Appointments/></div>}
    </main></>
}
