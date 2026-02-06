import os
import json
import base64
import hashlib
from Crypto.Cipher import AES
from loguru import logger

class CryptoUtils:
    """
    Utility class for AES encryption/decryption compatible with CryptoJS.
    """
    
    @staticmethod
    def decrypt(json_str: str, passphrase: str) -> dict | None:
        """
        Decrypt a JSON string encrypted with CryptoJS AES.
        """
        try:
            json_data = json.loads(json_str)
            salt = bytes.fromhex(json_data["s"])
            iv = bytes.fromhex(json_data["iv"])
            ct = base64.b64decode(json_data["ct"])

            concated_passphrase = passphrase.encode() + salt
            result = hashlib.md5(concated_passphrase).digest()
            for _ in range(1, 3):
                result += hashlib.md5(result + concated_passphrase).digest()
            key = result[:32]

            cipher = AES.new(key, AES.MODE_CBC, iv)
            decrypted_data = cipher.decrypt(ct)

            return json.loads(CryptoUtils._unpad(decrypted_data).decode('utf-8'))
        except (json.JSONDecodeError, ValueError) as e:
            logger.error(f"Error decrypting data: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error during decryption: {e}")
            return None

    @staticmethod
    def _unpad(s: bytes) -> bytes:
        return s[:-s[-1]]


def add_base64_padding(b64_string: str) -> str:
    """Ensure base64 string has correct padding."""
    return b64_string + '=' * (-len(b64_string) % 4)


def decode_passphrase(r: str, e: str) -> str:
    """
    Decode the passphrase used for decryption.
    Legacy implementation refactored for clarity.
    """
    try:
        r_list = [r[i:i + 2] for i in range(2, len(r), 4)]
        m_padded = add_base64_padding(e[::-1])
        decoded_m = base64.b64decode(m_padded).decode('utf-8')
        
        decoded_m_list = decoded_m.split("|")
        return "".join("\\x" + r_list[int(s)] for s in decoded_m_list if s.isdigit() and int(s) < len(r_list))
    except Exception as e:
        logger.error(f"Passphrase decoding error: {e}")
        return ""
