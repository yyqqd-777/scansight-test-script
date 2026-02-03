def ip_to_hex(data):
    parts = data.split('.')
    return len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)


print(ip_to_hex("192.168.31.65"))