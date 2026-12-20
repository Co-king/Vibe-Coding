import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { LogOut, PawPrint, Plus } from 'lucide-react'
import { navigate } from './navigation'

export type User = { id: number; name: string }
type Pet = { id: number; name: string; species: string | null; breed: string | null; age_years: string | null }
type PetDetails = Omit<Pet, 'id'>

function PetFields({pet}: {pet?: Pet}) {
  return <>
    <label>宠物名<input name="name" required maxLength={100} defaultValue={pet?.name}/></label>
    <label>种类<input name="species" placeholder="猫、狗等" required={!pet || pet.species !== null}
      maxLength={40} defaultValue={pet?.species ?? ''}/></label>
    <label>品种（选填）<input name="breed" maxLength={80} defaultValue={pet?.breed ?? ''}/></label>
    <label>年龄（选填，岁）<input name="age_years" type="number" min={0} max={100} step={0.1}
      defaultValue={pet?.age_years ?? ''}/></label>
  </>
}

export async function currentUser(signal: AbortSignal): Promise<User | null> {
  const response = await fetch('/api/auth/me', { signal })
  if (response.status === 401) return null
  if (!response.ok) throw new Error('暂时无法读取账号状态')
  return response.json()
}

async function post(path: string, data?: object) {
  return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data) })
}

export function SignOutButton() {
  const query = useQueryClient()
  const logout = useMutation({
    mutationFn: async () => {
      const response = await post('/api/auth/logout')
      if (!response.ok) throw new Error('退出失败，请重试。')
    },
    onSuccess: () => {
      query.clear()
      location.replace('/')
    },
  })
  return <div className="profile-signout">
    <button className="minor" disabled={logout.isPending} onClick={() => logout.mutate()}>
      <LogOut size={16}/>{logout.isPending ? '正在退出…' : '退出登录'}
    </button>
    {logout.isError && <p role="alert">{logout.error.message}</p>}
  </div>
}

export function Account() {
  const query = useQueryClient()
  const booking = new URLSearchParams(location.search).get('addPet')
  const [adding, setAdding] = useState(!!booking && /^\d+$/.test(booking))
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null)
  const [editing, setEditing] = useState<Pet | null>(null)
  const update = useMutation({
    mutationFn: async ({id, changes}: {id: number; changes: Partial<PetDetails>}): Promise<Pet> => {
      const res = await fetch('/api/pets/' + id, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(changes),
      })
      if (res.status === 401) throw Error('登录已过期，请重新登录。')
      if (res.status === 404) throw Error('找不到该宠物登记，请刷新列表。')
      if (!res.ok) throw Error('保存失败，请检查宠物资料后重试。')
      return res.json()
    },
    onSuccess: pet => {
      setEditing(null)
      query.setQueryData<Pet[]>(['pets'], rows => rows?.map(row => row.id === pet.id ? pet : row))
      void query.invalidateQueries({queryKey: ['pets']})
      void query.invalidateQueries({queryKey: ['appointments']})
    },
  })
  const remove = useMutation({
    mutationFn: async (pet: Pet) => {
      const res = await fetch('/api/pets/' + pet.id, {method:'DELETE'})
      if (!res.ok) throw Error(res.status === 401 ? '登录已过期，请重新登录。' : '删除失败，请重试。')
      return pet
    },
    onSuccess: pet => {
      setConfirmDelete(null)
      query.setQueryData<Pet[]>(['pets'], rows => rows?.filter(row => row.id !== pet.id))
      void query.invalidateQueries({queryKey:['pets']})
    },
  })
  const pets = useQuery({
    queryKey: ['pets'],
    queryFn: async ({ signal }): Promise<Pet[]> => {
      const response = await fetch('/api/pets', { signal })
      if (!response.ok) throw new Error('宠物列表暂不可用')
      return response.json()
    },
  })
  const add = useMutation({
    mutationFn: async (data: object) => {
      const response = await post('/api/pets', data)
      if (!response.ok) throw new Error('保存失败，请检查宠物资料和登录状态。')
    },
    onSuccess: () => {
      void query.invalidateQueries({ queryKey: ['pets'] })
      if (booking && /^\d+$/.test(booking)) { navigate('/booking/' + booking); return }
      setAdding(false)
    },
  })
  function savePet(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    add.mutate({ ...fields, breed: String(fields.breed).trim() || null, age_years: fields.age_years || null })
  }
  function updatePet(event: FormEvent<HTMLFormElement>, original: Pet) {
    event.preventDefault()
    if (update.isPending) return
    const fields = new FormData(event.currentTarget)
    const changes: Partial<PetDetails> = {}
    for (const field of ['name', 'species', 'breed', 'age_years'] as const) {
      const input = event.currentTarget.elements.namedItem(field) as HTMLInputElement
      const value = String(fields.get(field) ?? '').trim()
      const previous = original[field]
      if (input.required && !value) {
        input.value = ''
        input.reportValidity()
        return
      }
      if (value === (previous ?? '')) continue
      if (field === 'age_years' && value && previous && Number(value) === Number(previous)) continue
      if (field === 'name' || field === 'species') changes[field] = value
      else changes[field] = value || null
    }
    if (!Object.keys(changes).length) {
      setEditing(null)
      return
    }
    update.mutate({id: original.id, changes})
  }
  return <section id="account" className="account">
    <div className="section-title">
      <h2>我的宠物</h2>
    </div>

      {pets.isPending && <p role="status">正在加载宠物资料…</p>}
      {pets.isError && <p role="alert">宠物列表暂不可用。<button onClick={() => pets.refetch()}>重试</button></p>}
      {pets.data?.length === 0 && <p>暂无已登记宠物</p>}
      {pets.data?.length ? <ul className="pets">{pets.data.map(pet =>
        <li key={pet.id}><PawPrint size={17}/><strong>{pet.name}</strong>
          <span>{[pet.species, pet.breed, pet.age_years === null ? null : `${Number(pet.age_years)} 岁`].filter(Boolean).join(' · ')}</span>
          {editing?.id === pet.id ? <form className="fields pet-edit" onSubmit={event => updatePet(event, editing)}>
            <fieldset disabled={update.isPending}>
              <legend>修改{editing.name}的资料</legend>
              <PetFields pet={editing}/>
              <div className="form-actions">
                <button className="primary">{update.isPending ? '正在保存…' : '保存修改'}</button>
                <button type="button" className="minor" onClick={() => { setEditing(null); update.reset() }}>取消</button>
              </div>
            </fieldset>
            {update.isError && <p role="alert">{update.error.message}</p>}
          </form> : confirmDelete === pet.id ? <div className="form-actions">
            <span>删除{pet.name}的登记？已有预约会保留。</span>
            <button className="minor" disabled={remove.isPending} onClick={()=>remove.mutate(pet)}>确认删除</button>
            <button className="minor" disabled={remove.isPending} onClick={()=>{setConfirmDelete(null);remove.reset()}}>返回</button>
          </div> : <>
            <button className="minor" aria-label={'修改'+pet.name+'的资料'} disabled={update.isPending || remove.isPending}
              onClick={() => { update.reset(); setConfirmDelete(null); setEditing(pet) }}>修改</button>
            <button className="minor" aria-label={'删除'+pet.name+'的登记'} disabled={remove.isPending || update.isPending}
              onClick={()=>{remove.reset();update.reset();setEditing(null);setConfirmDelete(pet.id)}}>删除</button>
          </>}
        </li>)}</ul> : null}
      {remove.isError && <p role="alert">{remove.error.message}</p>}
      {remove.isSuccess && <p role="status">已删除{remove.data.name}的登记。</p>}
      {update.isSuccess && <p role="status">已保存{update.data.name}的资料。</p>}
      {!adding && <button className="minor" onClick={() => { add.reset(); setAdding(true) }}><Plus size={16}/>添加宠物</button>}
      {adding && <form className="fields" onSubmit={savePet}>
        <PetFields/>
        <div className="form-actions"><button className="primary" disabled={add.isPending}>保存宠物</button>
          <button type="button" className="minor" disabled={add.isPending} onClick={() => setAdding(false)}>取消</button></div>
        {add.isError && <p role="alert">{add.error.message}</p>}
      </form>}
  </section>
}
