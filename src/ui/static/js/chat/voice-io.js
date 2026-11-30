/**
 * /chat 页语音录入 (ASR) 与朗读合成 (TTS) 模块
 */
(function () {
    class _Mixin {
    /**
     * 切换语音输入录制状态
     */
    async toggleVoiceInput() {
        if (this.isRecording) {
            this.stopVoiceRecording();
        } else {
            await this.startVoiceRecording();
        }
    }

    async startVoiceRecording() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            Utils.notify('当前浏览器不支持语音录制', 'error');
            return;
        }

        try {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            this.audioChunks = [];
            this.mediaRecorder = new MediaRecorder(stream);

            this.mediaRecorder.addEventListener('dataavailable', (e) => {
                if (e.data && e.data.size > 0) this.audioChunks.push(e.data);
            });

            this.mediaRecorder.addEventListener('stop', () => {
                stream.getTracks().forEach(track => track.stop());
                this.handleRecordingStop();
            });

            this.mediaRecorder.start();
            this.isRecording = true;

            const btn = document.getElementById('btn-voice-input');
            btn.classList.add('recording');
            btn.title = '点击停止录音';

            Utils.notify('开始录音...', 'info');
        } catch (error) {
            console.error('无法访问麦克风:', error);
            Utils.notify('无法访问麦克风: ' + error.message, 'error');
        }
    }

    stopVoiceRecording() {
        if (this.mediaRecorder && this.isRecording) {
            this.mediaRecorder.stop();
            this.isRecording = false;

            const btn = document.getElementById('btn-voice-input');
            btn.classList.remove('recording');
            btn.title = '语音输入';
        }
    }

    async handleRecordingStop() {
        if (this.audioChunks.length === 0) return;

        const audioBlob = new Blob(this.audioChunks, { type: 'audio/webm' });
        this.audioChunks = [];

        UIComponents.showLoading('识别语音中...');
        try {
            const result = await API.speech.transcribe(audioBlob);
            const input = document.getElementById('message-input');
            if (result.text) {
                input.value = (input.value ? input.value + ' ' : '') + result.text;
                input.focus();
            } else {
                Utils.notify('未识别到语音内容', 'warning');
            }
        } catch (error) {
            console.error('语音识别失败:', error);
            Utils.notify('语音识别失败: ' + error.message, 'error');
        } finally {
            UIComponents.hideLoading();
        }
    }

    /**
     * 播放/停止文字转语音
     */
    async toggleSpeech(btn, text) {
        // 如果点击的是正在播放的按钮，停止播放
        if (this.currentAudio && this.currentPlayingBtn === btn) {
            this.stopSpeech();
            return;
        }

        // 停止其他正在播放的音频
        this.stopSpeech();

        btn.textContent = '⏳';
        try {
            const audioBlob = await API.speech.synthesize(text);
            const audioUrl = URL.createObjectURL(audioBlob);
            const audio = new Audio(audioUrl);

            this.currentAudio = audio;
            this.currentPlayingBtn = btn;

            btn.textContent = '⏹️';
            btn.classList.add('playing');

            audio.addEventListener('ended', () => {
                URL.revokeObjectURL(audioUrl);
                btn.textContent = '🔊';
                btn.classList.remove('playing');
                if (this.currentAudio === audio) {
                    this.currentAudio = null;
                    this.currentPlayingBtn = null;
                }
            });

            await audio.play();
        } catch (error) {
            console.error('语音播放失败:', error);
            Utils.notify('语音播放失败: ' + error.message, 'error');
            btn.textContent = '🔊';
            btn.classList.remove('playing');
        }
    }

    stopSpeech() {
        if (this.currentAudio) {
            this.currentAudio.pause();
            this.currentAudio.currentTime = 0;
            this.currentAudio = null;
        }
        if (this.currentPlayingBtn) {
            this.currentPlayingBtn.textContent = '🔊';
            this.currentPlayingBtn.classList.remove('playing');
            this.currentPlayingBtn = null;
        }
    }

    }
    const descriptors = Object.getOwnPropertyDescriptors(_Mixin.prototype);
    delete descriptors.constructor;
    window.ChatVoiceMixin = descriptors;
})();
