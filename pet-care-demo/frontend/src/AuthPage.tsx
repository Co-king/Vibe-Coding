import { useState, type FormEvent } from 'react'
import { ArrowLeft, PawPrint } from 'lucide-react'

import { ProfileFields } from './ProfileFields'

export function AuthPage({ register }: { register: boolean }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [registered, setRegistered] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const form = event.currentTarget
    const fields = Object.fromEntries(new FormData(form))
    setError('')
    if (register && fields.password !== fields.confirm_password) {
      setError('两次输入的密码不一致。')
      const confirmation = form.elements.namedItem('confirm_password')
      if (confirmation instanceof HTMLInputElement) confirmation.focus()
      return
    }
    if (new TextEncoder().encode(String(fields.password)).length > 72) {
      setError('密码超过 72 字节，请缩短后重试。')
      return
    }
    setBusy(true)
    try {
      const response = await fetch(register ? '/api/auth/register' : '/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(fields),
      })
      if (!response.ok) {
        setError(response.status === 409 ? '该用户名已被使用。'
          : response.status === 401 ? '用户名或密码不正确。'
          : response.status === 422 ? '请核对账号资料和密码长度。'
          : '账号服务暂不可用，请稍后重试。')
        return
      }
      if (register) setRegistered(true)
      else {
        const booking = new URLSearchParams(location.search).get('booking')
        location.assign(booking && /^\d+$/.test(booking) ? '/booking/' + booking : '/')
      }
    } catch {
      setError('连接失败，请稍后重试。')
    } finally {
      setBusy(false)
    }
  }

  return <>
    <header><PawPrint/> 爪间 <span>宠物护理</span><a href="/"><ArrowLeft size={16}/> 返回首页</a></header>
    <main className="auth-page">
      <h1>{registered ? '注册成功' : register ? '注册账号' : '登录账号'}</h1>
      {registered ? <a className="primary" href="/login">前往登录</a> : <>
        <form className="fields auth-fields" onSubmit={submit}>
          {register ? <ProfileFields/> : <label>用户名<input name="username" autoComplete="username" required maxLength={254}/></label>}
          <label>密码<input name="password" type="password" autoComplete={register ? 'new-password' : 'current-password'}
            required minLength={8} maxLength={72}/></label>
          {register && <label>再次输入密码<input name="confirm_password" type="password" autoComplete="new-password"
            required minLength={8} maxLength={72}/></label>}
          {error && <p role="alert">{error}</p>}
          <button className="primary" disabled={busy}>{busy ? '正在提交…' : register ? '注册' : '登录'}</button>
        </form>
        <p className="auth-switch"><a href={register ? '/login' : '/register'}>
          {register ? '已有账号，去登录' : '创建账号'}
        </a></p>
      </>}
    </main>
  </>
}
