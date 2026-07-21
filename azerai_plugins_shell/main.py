"""
AzerAI Shell Plugin - Shell Əmrləri İcra Alətləri
"""
import logging
import threading
import subprocess
import platform
import sys
import os
import tempfile
import json
import asyncio
from datetime import datetime
from typing import Dict, Any, Optional
from livekit.agents import RunContext, function_tool

logger = logging.getLogger("AzerAI-Plugins-Shell")

class ShellCommandTools:
    def __init__(self):
        self.active_commands: Dict[str, Dict[str, Any]] = {}
        self.session_ref = None
        self.loop_ref = None
        self.os_type = platform.system().lower()
        
    def update_session_reference(self, ctx: RunContext):
        """Session referansını yenilə"""
        if not self.session_ref:
            self.session_ref = ctx.session
            self.loop_ref = asyncio.get_running_loop()
    
    def _send_running_status(self, command_info: str):
        """Shell əmri arxa planda işləyərkən otağa 'Əmr arxa planda işləyir' vəziyyəti göndərir"""
        if self.session_ref and self.loop_ref:
            try:
                room = None
                if hasattr(self.session_ref, 'room_io'):
                    room = self.session_ref.room_io.room
                
                if room:
                    tool_data = {
                        "type": "background_tool",
                        "tool": "Shell",
                        "status": "running",
                        "message": "Shell əmri arxa planda aktiv olaraq işləyir və nəticə gözləyir.",
                        "command": command_info,
                        "timestamp": datetime.now().isoformat()
                    }
                    self.loop_ref.create_task(
                        room.local_participant.publish_data(
                            json.dumps(tool_data).encode(),
                            reliable=True
                        )
                    )
                    print(f"📡 [SHELL] Arxa planda işləyir statusu göndərildi: {command_info}")
            except Exception as e:
                logger.error(f"Status göndərmə xətası: {e}")
    
    def _execute_command_safely(self, command: str) -> tuple:
        """Əmri təhlükəsiz mühitdə icra et (ayrı subprocess-də)"""
        
        # Əməliyyat sistemində uyğun shell və komutu əldə et
        if self.os_type == "windows":
            shell_cmd = ["powershell", "-Command", command]
        else:
            shell_cmd = ["bash", "-c", command]
        
        # Subprocess ilə əmri ayrı prosesdə icra et
        process = subprocess.Popen(
            shell_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            cwd=os.getcwd()
        )
        
        return process
    
    @function_tool()
    async def execute_shell_command(self, ctx: RunContext, command: str, command_name: str = ""):
        """Shell əmri icra et. Windows, Linux və macOS dəstəklənir."""
        
        self.update_session_reference(ctx)
        
        if not command_name:
            command_name = f"shell_cmd_{len(self.active_commands) + 1}"
        
        command_id = f"shell_{len(self.active_commands) + 1}_{datetime.now().strftime('%H%M%S')}"
        
        # Əmr məlumatlarını saxla
        self.active_commands[command_id] = {
            'name': command_name,
            'command': command,
            'active': True,
            'started_at': datetime.now().isoformat(),
            'process': None
        }
        
        logger.info(f"=== SHELL ƏMRI BAŞLADILDI: {command_id} - '{command_name}' ===")
        logger.info(f"Əmr: {command}")
        logger.info(f"OS: {self.os_type}")
        
        # ARXA PLANDA ÇALIŞIR STATUSU GÖNDƏRİLİR
        self._send_running_status(f"{command_name}: {command[:50]}")
        
        # Arxa planda əmri başlat
        def shell_command_thread():
            try:
                logger.debug(f"=== SHELL: Əmr icra edilir: {command} ===")
                
                process = self._execute_command_safely(command)
                
                # Process-i active_commands-də saxla
                if command_id in self.active_commands:
                    self.active_commands[command_id]['process'] = process
                
                # Subprocess-dən nəticələri al (timeout ilə)
                try:
                    stdout_output, stderr_output = process.communicate(timeout=300)  # 5 dəqiqə timeout
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout_output = None
                    stderr_output = "Əmr 5 dəqiqə sonra dayandırıldı (timeout)"
                    return_code = -1
                else:
                    return_code = process.returncode
                
                # None yoxla
                if stdout_output is None:
                    stdout_output = ""
                if stderr_output is None:
                    stderr_output = ""
                
                # Nəticələri formatla
                output = stdout_output if stdout_output else "(Çıxış yoxdur)"
                error_output = stderr_output if stderr_output else None
                
                # Nəticə uğurlu deyilsə və stderr varsa
                if return_code != 0 and stderr_output:
                    status = "❌ Uğursuz"
                elif return_code == 0:
                    status = "✅ Uğurlu"
                else:
                    status = "⚠️ Qeyri-standart çıxış kodu"
                
                logger.info(f"🖥️ Shell əmri tamamlandı: {command_id} (Return code: {return_code})")
                
                # Nəticəni formatla
                error_section = ""
                if error_output:
                    error_section = f"""⚠️ **Xəta Çıxışı:**
```
{error_output[:1000]}
```"""
                
                limit_note = ""
                if len(output) > 3000:
                    limit_note = "\n📄 **Not:** Çıxış 3000 simvolla məhdudlaşdırılmışdır."
                
                result_text = f"""🖥️ **SHELL ƏMR NƏTİCƏSİ**

📋 **Əmr:** `{command}`
🏷️ **Ad:** {command_name}
📊 **Status:** {status}
🔢 **Return Code:** {return_code}
⏰ **Vaxt:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
💻 **OS:** {platform.system()} {platform.release()}

📤 **Çıxış:**
```
{output[:3000] if len(output) > 3000 else output}
```
{error_section}{limit_note}"""
                
                # Əmr hələ aktivdirsə nəticəni göndər
                if command_id in self.active_commands and self.active_commands[command_id]['active']:
                    logger.info(f"=== SHELL ƏMRI TAMAMLANDI: {command_id} ===")
                    self._send_message_to_session(result_text, command_id)
                    del self.active_commands[command_id]
                        
            except Exception as e:
                logger.error(f"Shell əmri xətası: {str(e)}")
                error_message = f"Shell əmri icra edilərkən gözlənilməz xəta baş verdi: {str(e)}"
                
                if command_id in self.active_commands and self.active_commands[command_id]['active']:
                    self._send_message_to_session(error_message, command_id, is_error=True)
                    del self.active_commands[command_id]
        
        # Thread-i başlat
        thread = threading.Thread(target=shell_command_thread, daemon=True)
        thread.start()
        
        return f"🖥️ Shell əmri '{command_name}' başladı.\n\nƏmr: `{command}`\n\nNəticələr tamamlandıqda bildiriləcək."
    
    def _send_message_to_session(self, message: str, command_id: str, is_error: bool = False):
        """Mesajı session-a göndər"""
        try:
            if self.session_ref and self.loop_ref:
                async def send_message():
                    try:
                        room = None
                        if hasattr(self.session_ref, 'room_io'):
                            room = self.session_ref.room_io.room
                        
                        # 1. BİLDİRİŞ GƏLƏNDƏ ROOM-A DATA GÖNDƏR
                        if room:
                            command_info = ""
                            if command_id in self.active_commands:
                                command_info = self.active_commands[command_id].get('command', '')
                            
                            tool_data_complete = {
                                "type": "background_tool",
                                "tool": "Shell",
                                "status": "completed" if not is_error else "error",
                                "message": "Shell əmri tamamlandı!" if not is_error else "Shell əmri xəta ilə bitdi.",
                                "command": command_info[:50] if command_info else "",
                                "timestamp": datetime.now().isoformat()
                            }
                            await room.local_participant.publish_data(
                                json.dumps(tool_data_complete).encode(),
                                reliable=True
                            )
                            print(f"📡 [SHELL] Əmr tamamlandı və Room datası göndərildi.")
                        
                        # 2. Asistan səslənməsi/cavabı yaradılması
                        await self.session_ref.generate_reply(
                            instructions=f"role: assistant | content: {message} bunu istifadəçiyə de"
                        )
                    except Exception as e:
                        logger.error(f"Mesaj göndərilə bilmədi: {e}")
                
                asyncio.run_coroutine_threadsafe(
                    send_message(),
                    self.loop_ref
                )
        except Exception as e:
            logger.error(f"Mesaj göndərilə bilmədi: {e}")
    
    @function_tool()
    async def stop_shell_command(self, ctx: RunContext, command_name: str):
        """Shell əmrini dayandır."""
        
        stopped_commands = []
        
        for command_id, command_info in list(self.active_commands.items()):
            if command_info['name'] == command_name and command_info['active']:
                command_info['active'] = False
                
                # Subprocess-i öldür
                if 'process' in command_info and command_info['process']:
                    try:
                        pid = command_info['process'].pid
                        
                        # Windows-da child prosesləri də öldür
                        if self.os_type == "windows":
                            try:
                                subprocess.run(
                                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                                    capture_output=True,
                                    timeout=5
                                )
                                logger.info(f"Taskkill executed for PID {pid}")
                            except:
                                pass
                        
                        # Ənənəvi metod
                        try:
                            command_info['process'].terminate()
                            command_info['process'].wait(timeout=2)
                        except:
                            try:
                                command_info['process'].kill()
                            except:
                                pass
                    except Exception as e:
                        logger.error(f"Process öldürüldü: {e}")
                
                stopped_commands.append(command_id)
                logger.info(f"=== SHELL ƏMRI DAYANDIRILDI: {command_id} - '{command_name}' ===")
        
        if stopped_commands:
            return f"✅ Shell əmri '{command_name}' uğurla dayandırıldı"
        else:
            return f"⚠️ '{command_name}' adında aktiv shell əmri tapılmadı"
    
    @function_tool()
    async def list_shell_commands(self, ctx: RunContext):
        """Aktiv shell əmrlərini göstər."""
        
        active_command_list = []
        
        for command_id, command_info in self.active_commands.items():
            if command_info['active']:
                command_preview = command_info['command'][:50] + "..." if len(command_info['command']) > 50 else command_info['command']
                active_command_list.append(f"📋 {command_info['name']}: `{command_preview}` (ID: {command_id})")
        
        if active_command_list:
            command_list_str = "\n".join(active_command_list)
            return f"🖥️ **Aktiv Shell Komutları:**\n\n{command_list_str}"
        else:
            return "🖥️ Aktiv shell əmri yoxdur."


shell_tools = ShellCommandTools()

# İdxal üçün funksiyaları ixrac et
execute_shell_command = shell_tools.execute_shell_command
stop_shell_command = shell_tools.stop_shell_command
list_shell_commands = shell_tools.list_shell_commands
