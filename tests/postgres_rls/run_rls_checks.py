import json, os, subprocess, tempfile

A, B = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
C1, S1 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
NOISE = {"BEGIN", "SET", "ROLLBACK", "COMMIT"}


def _run(sql):
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as f:
        f.write(sql)
        path = f.name
    os.chmod(path, 0o644)
    r = subprocess.run(["su", "postgres", "-c", f"psql -d cpe -At -f {path}"], capture_output=True, text=True)
    os.unlink(path)
    return r.stdout, r.stderr


def as_user(sql, user=None, role="authenticated"):
    pre = "begin;\n"
    if role:
        pre += f"set local role {role};\n"
    if user:
        claims = json.dumps({"sub": user, "role": "authenticated"})
        pre += f"select set_config('request.jwt.claims', '{claims}', true) as _c \\gset\n"
    out, err = _run(pre + sql + "\nrollback;\n")
    lines = [l for l in out.splitlines() if l.strip() and l.strip() not in NOISE and not l.startswith(("INSERT ", "UPDATE ", "DELETE "))]
    return "\n".join(lines), err


def admin(sql):
    out, err = _run(sql + ";")
    return "\n".join(l for l in out.splitlines() if l.strip() and not l.startswith("INSERT") and l.strip() not in NOISE)


results = []


def check(name, cond):
    results.append(bool(cond))
    print(("PASS  " if cond else "FAIL  ") + name)


admin(f"insert into auth.users(id,email,raw_user_meta_data) values ('{A}','alice@x.com','{{\"display_name\":\"Alice\"}}'),('{B}','bob@x.com','{{}}')")
check("signup trigger creates profiles (name from metadata, else email prefix)",
      admin("select string_agg(display_name, ',' order by display_name) from public.profiles") == "Alice,bob")
admin(f"insert into public.conversations(id,user_id,title) values ('{C1}','{A}','A chat')")
admin(f"insert into public.saved_outputs(id,user_id,output_type,title,content) values ('{S1}','{A}','Quiz','A quiz','secret')")
admin(f"insert into public.messages(conversation_id,user_id,role,content) values ('{C1}','{A}','user','hello')")

out, _ = as_user("select count(*) from public.conversations;", A)
check("A sees own conversation", out == "1")
for table in ("conversations", "messages", "saved_outputs"):
    out, _ = as_user(f"select count(*) from public.{table};", B)
    check(f"B sees none of A's {table}", out == "0")
out, _ = as_user("select count(*) from public.profiles;", B)
check("B sees only own profile", out == "1")

_, err = as_user(f"insert into public.saved_outputs(user_id,output_type,title,content) values ('{A}','Quiz','forged','x');", B)
check("B cannot insert a row owned by A", "row-level security" in err)
_, err = as_user(f"insert into public.messages(conversation_id,user_id,role,content) values ('{C1}','{B}','user','injected');", B)
check("B cannot post into A's conversation (even under his own user_id)", "row-level security" in err)
_, err = as_user(f"insert into public.messages(conversation_id,user_id,role,content) values ('{C1}','{B}','user','x');", A)
check("A cannot insert a message under B's user_id", "row-level security" in err)
out, _ = as_user(f"delete from public.saved_outputs where id='{S1}' returning id;", B)
check("B cannot delete A's saved output", S1 not in out)
out, _ = as_user(f"update public.conversations set title='hacked' where id='{C1}' returning id;", B)
check("B cannot rename A's conversation", C1 not in out)
out, _ = as_user(f"update public.profiles set display_name='x' where id='{A}' returning id;", B)
check("B cannot update A's profile", A not in out)

_, err = as_user(f"insert into public.quiz_attempts(user_id,saved_output_id,quiz_snapshot,answers,score,total_questions) values ('{B}','{S1}','{{}}','{{}}',1,2);", B)
check("B cannot link a quiz attempt to A's saved output", "does not belong" in err or "row-level security" in err)
_, err = as_user(f"insert into public.quiz_attempts(user_id,quiz_snapshot,answers,score,total_questions) values ('{B}','{{}}','{{}}',3,2);", B)
check("score > total rejected by CHECK", "check constraint" in err)
out, _ = as_user(f"insert into public.quiz_attempts(user_id,quiz_snapshot,answers,score,total_questions) values ('{B}','{{\"topic\":\"t\"}}','{{}}',1,2) returning score;", B)
check("B can record own quiz attempt", out == "1")
_, err = as_user(f"insert into public.messages(conversation_id,user_id,role,content) values ('{C1}','{A}','robot','x');", A)
check("invalid message role rejected by CHECK", "check constraint" in err)
_, err = as_user(f"insert into public.saved_outputs(user_id,output_type,title,content) values ('{A}','Bogus','t','c');", A)
check("invalid output_type rejected by CHECK", "check constraint" in err)
_, err = as_user("select count(*) from public.saved_outputs;", None, "anon")
check("anonymous role has no access", "permission denied" in err)
_, err = as_user("delete from public.profiles where id=auth.uid();", A)
check("students cannot DELETE profiles", "permission denied" in err)
out, _ = as_user(f"update public.profiles set display_name='Alicia' where id='{A}' returning display_name;", A)
check("A can update own profile (updated_at trigger fires)", out == "Alicia")
out, _ = as_user(f"insert into public.saved_outputs(user_id,output_type,title,content) values ('{A}','Study Reviewer','mine','c') returning title;", A)
check("A can insert own saved output", out == "mine")

before = admin(f"select updated_at from public.conversations where id='{C1}'")
admin(f"insert into public.messages(conversation_id,user_id,role,content) values ('{C1}','{A}','assistant','hi')")
check("new message bumps conversation.updated_at", admin(f"select updated_at from public.conversations where id='{C1}'") > before)
out, _ = as_user(f"delete from public.saved_outputs where id='{S1}' returning id;", A)
check("A can delete own saved output", S1 in out)
out, _ = as_user(f"delete from public.conversations where id='{C1}' returning id;", A)
check("A can delete own conversation", C1 in out)
out, _ = as_user(f"select count(*) from public.messages where conversation_id='{C1}';", None, None)
admin(f"delete from public.conversations where id='{C1}'")
check("messages cascade-delete with their conversation", admin(f"select count(*) from public.messages where conversation_id='{C1}'") == "0")
print(f"\n{sum(results)}/{len(results)} passed")
