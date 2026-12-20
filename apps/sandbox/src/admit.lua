if redis.call("EXISTS", KEYS[1]) == 1 then return -1 end
local deadline = tonumber(ARGV[1])
local ceiling = tonumber(ARGV[2])
local saved = redis.call("HMGET", KEYS[2], "deadline", "ceiling", "used")
if saved[1] then
    deadline = math.min(deadline, tonumber(saved[1]))
    if ceiling == 0 then ceiling = tonumber(saved[2]) end
    ceiling = math.min(ceiling, tonumber(saved[2]))
end
local now = tonumber(redis.call("TIME")[1])
if deadline <= now then return -2 end
local used = tonumber(saved[3]) or 0
if ceiling > 0 and used >= ceiling then return -3 end
if KEYS[3] and not redis.call("SET", KEYS[3], 1, "EXAT", math.min(deadline, now + 120), "NX") then return -4 end
if ceiling == 0 then return deadline end
redis.call("HSET", KEYS[2], "deadline", deadline, "ceiling", ceiling, "used", used + 1)
if not saved[1] then redis.call("EXPIRE", KEYS[2], tonumber(ARGV[3])) end
return deadline
