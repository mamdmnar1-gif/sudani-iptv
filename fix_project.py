import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. تعديل مسار التسجيل إلى mkv في channels_screen
    path = os.path.join(app_dir, 'lib/features/channels/channels_screen.dart')
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace('_$ts.ts', '_$ts.mkv')
        with open(path, 'w', encoding='utf-8') as f: f.write(c)

    # 2. إصلاح background_recording_service (إضافة المتغيرات الناقصة وتعديل وقت الانتظار)
    path = os.path.join(app_dir, 'lib/core/background_recording_service.dart')
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        
        # إصلاح وقت الانتظار
        c = c.replace('i < 20', 'i < 50')
        c = c.replace('milliseconds: 150', 'milliseconds: 200')
        c = c.replace('milliseconds: 300', 'milliseconds: 1000')
        
        # إضافة المتغيرات الناقصة (Getters) ليتوافق مع شاشة المشغل
        if 'String? get recordingChannelId' not in c:
            c = c.replace(
                'bool get isRecording => _current != null;',
                'bool get isRecording => _current != null;\n  String? get recordingChannelId => _current == null ? null : _channelId;\n  Duration get recordingElapsed => _current?.elapsed ?? Duration.zero;'
            )
            # احتياطي في حال لم يوجد السطر السابق
            if 'String? get recordingChannelId' not in c:
                c = c.replace(
                    'class BackgroundRecordingService {',
                    'class BackgroundRecordingService {\n  String? get recordingChannelId => _channelId;\n  Duration get recordingElapsed => _current?.elapsed ?? Duration.zero;\n'
                )
        
        # إصلاح دالة stopRecording لتُرجع Future<bool>
        if 'Future<void> stopRecording()' in c:
            c = c.replace('Future<void> stopRecording()', 'Future<bool> stopRecording() => _finishRecording();')
        elif 'void stopRecording()' in c:
            c = c.replace('void stopRecording()', 'Future<bool> stopRecording() => _finishRecording();')
            
        with open(path, 'w', encoding='utf-8') as f: f.write(c)

    # 3. إصلاح محرك mpv
    path = os.path.join(app_dir, 'lib/core/mpv_stream_recorder.dart')
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace("await _trySetProperty(player, 'stream-record', '');", "await _trySetProperty(player, 'stream-record', '');\n      await Future.delayed(const Duration(milliseconds: 800));")
        with open(path, 'w', encoding='utf-8') as f: f.write(c)

    # 4. استبدال شاشة المشغل
    dart_code = """import 'dart:async';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';
import 'package:path_provider/path_provider.dart';
import '../../core/models.dart';
import '../../core/favorites_service.dart';
import '../../core/watch_stats_service.dart';
import '../../core/background_recording_service.dart';
import '../../core/recording_duration_picker.dart';

class PlayerScreen extends StatefulWidget {
  final Channel channel;
  const PlayerScreen({super.key, required this.channel});

  @override
  State<PlayerScreen> createState() => _PlayerScreenState();
}

class _PlayerScreenState extends State<PlayerScreen> {
  late final Player _player;
  late final VideoController _controller;

  bool _isRecording = false;
  Duration _recordingElapsed = Duration.zero;
  StreamSubscription? _progressSub;
  StreamSubscription? _stoppedSub;

  @override
  void initState() {
    super.initState();
    SystemChrome.setPreferredOrientations([DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);

    _player = Player();
    _controller = VideoController(_player);
    _player.open(Media(widget.channel.streamUrl));

    FavoritesService.instance.setLastWatched(widget.channel.id, widget.channel.name);
    WatchStatsService.instance.recordView(widget.channel.id);

    if (BackgroundRecordingService.instance.recordingChannelId == widget.channel.id) {
      _isRecording = true;
      _recordingElapsed = BackgroundRecordingService.instance.recordingElapsed;
    }

    _progressSub = BackgroundRecordingService.instance.progressStream.listen((data) {
      if (data != null && data['channelId'] == widget.channel.id && mounted) {
        setState(() {
          _isRecording = true;
          _recordingElapsed = Duration(seconds: data['elapsedSeconds']);
        });
      }
    });

    _stoppedSub = BackgroundRecordingService.instance.stoppedStream.listen((data) {
      if (data != null && data['channelId'] == widget.channel.id && mounted) {
        setState(() {
          _isRecording = false;
          _recordingElapsed = Duration.zero;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(data['success'] == true ? 'تم حفظ التسجيل بنجاح' : 'فشل حفظ التسجيل'),
            backgroundColor: data['success'] == true ? Colors.green : Colors.red,
          ),
        );
      }
    });
  }

  Future<void> _toggleRecording() async {
    if (_isRecording) {
      await BackgroundRecordingService.instance.stopRecording();
    } else {
      final chosen = await showRecordingDurationPicker(context);
      if (chosen == -1) return;

      try {
        final dir = await getApplicationDocumentsDirectory();
        final safeName = widget.channel.id.replaceAll(RegExp(r'[^A-Za-z0-9_\\-]'), '_');
        final ts = DateTime.now().millisecondsSinceEpoch;
        final outputPath = '${dir.path}/recordings/${safeName}_$ts.mkv';

        await BackgroundRecordingService.instance.startRecording(
          channelId: widget.channel.id,
          channelName: widget.channel.name,
          playlistUrl: widget.channel.streamUrl,
          outputPath: outputPath,
          maxDurationSeconds: chosen,
        );
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('تعذر بدء التسجيل: $e')));
        }
      }
    }
  }

  String _formatDuration(Duration d) {
    final h = d.inHours.toString().padLeft(2, '0');
    final m = (d.inMinutes % 60).toString().padLeft(2, '0');
    final s = (d.inSeconds % 60).toString().padLeft(2, '0');
    return h == '00' ? '$m:$s' : '$h:$m:$s';
  }

  @override
  void dispose() {
    _progressSub?.cancel();
    _stoppedSub?.cancel();
    _player.dispose();
    SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      body: Stack(
        children: [
          Center(child: Video(controller: _controller)),
          Positioned(
            top: 16, right: 16,
            child: IconButton(
              icon: const Icon(Icons.arrow_back, color: Colors.white),
              onPressed: () => Navigator.pop(context),
            ),
          ),
          Positioned(
            bottom: 16, right: 16,
            child: FloatingActionButton.extended(
              onPressed: _toggleRecording,
              backgroundColor: _isRecording ? Colors.red : Colors.blueGrey,
              icon: Icon(_isRecording ? Icons.stop : Icons.fiber_manual_record),
              label: Text(_isRecording ? _formatDuration(_recordingElapsed) : 'تسجيل'),
            ),
          ),
        ],
      ),
    );
  }
}
"""
    with open(os.path.join(app_dir, 'lib/features/player/player_screen.dart'), 'w', encoding='utf-8') as f: f.write(dart_code)

    # 5. إصلاح Gradle
    kts_path = os.path.join(app_dir, 'android/app/build.gradle.kts')
    groovy_path = os.path.join(app_dir, 'android/app/build.gradle')
    path = kts_path if os.path.exists(kts_path) else groovy_path
    is_kts = path == kts_path
    
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        if 'coreLibraryDesugaring' not in c:
            if is_kts:
                c = c.replace('android {', 'android {\n    compileOptions {\n        isCoreLibraryDesugaringEnabled = true\n    }')
                c += '\ndependencies {\n    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")\n}\n'
            else:
                c = c.replace('android {', 'android {\n    compileOptions {\n        coreLibraryDesugaringEnabled true\n    }')
                c += "\ndependencies {\n    coreLibraryDesugaring 'com.android.tools:desugar_jdk_libs:2.1.4'\n}\n"
            with open(path, 'w', encoding='utf-8') as f: f.write(c)

if __name__ == '__main__':
    main()
