export type Profile = { username: string; real_name: string; phone: string; gender: '男' | '女' }

export function ProfileFields({ profile }: { profile?: Profile }) {
  return <>
    <label>用户名<input name="username" autoComplete="username" required maxLength={64}
      defaultValue={profile?.username} pattern={'[\\p{L}\\p{N}_\\-]+'}
      title="可使用文字、数字、下划线和连字符"/></label>
    <label>真实姓名<input name="real_name" autoComplete="name" required maxLength={100}
      defaultValue={profile?.real_name}/></label>
    <label>电话<input name="phone" type="tel" autoComplete="tel" required maxLength={16}
      defaultValue={profile?.phone} pattern={'\\+?[0-9]{7,15}'} title="请输入 7 至 15 位数字，可在开头加 + 和国家或地区代码"/></label>
    <label>性别<select name="gender" required defaultValue={profile?.gender ?? ''}>
      <option value="" disabled>请选择</option><option>男</option><option>女</option>
    </select></label>
  </>
}
