import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. تعديل مسار التسجيل إلى mkv
    path = os.path.join(app_dir, 'lib/features/channels/channels_screen.dart')
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        c = c.replace('_$ts.ts', '_$ts.mkv')
        with open(path, 'w', encoding='utf-8') as f: f.write(c)

    # 2. إنشاء ملف mpv_stream_recorder.dart (لأنه كان مفقوداً)
    mpv_code = """import 'dart:async';
import 'dart:io';
import 'package:media_kit/media_kit.dart';

class MpvStreamRecorder {
  final String playlistUrl;
  final String outputPath;

  Player? _player;
  DateTime? _startedAt;
  bool _stopped = false;
  bool _fullyStopped = false;

  MpvStreamRecorder({required this.playlistUrl, required this.outputPath});

  Duration get elapsed =>
      _startedAt == null ? Duration.zero : DateTime.now().difference(_startedAt!);

  bool get isFullyStopped => _fullyStopped;

  void stop() => _stopped = true;

  Future<void> _trySetProperty(Player player, String name, String value) async {
    try {
      final dynamic p = player;
      final dynamic platform = p.platform;
      if (platform != null) {
        await platform.setProperty(name, value);
      }
    } catch (_) {}
  }

  Future<void> run() async {
    _startedAt = DateTime.now();
    await File(outputPath).parent.create(recursive: true);

    final player = Player();
    _player = player;

    try {
      try {
        await player.setVolume(0);
      } catch (_) {}

      await _trySetProperty(player, 'stream-record', outputPath);

      await player.open(Media(playlistUrl), play: true);

      int lastSize = 0;
      int stalledTicks = 0;
      const stallLimitTicks = 25;

      while (!_stopped) {
        await Future.delayed(const Duration(seconds: 1));
        if (_stopped) break;

        try {
          final f = File(outputPath);
          final size = await f.exists() ? await f.length() : 0;
          if (size <= lastSize) {
            stalledTicks++;
          } else {
            stalledTicks = 0;
          }
          lastSize = size;

          if (stalledTicks >= stallLimitTicks) {
            stalledTicks = 0;
            try {
              await player.open(Media(playlistUrl), play: true);
            } catch (_) {}
          }
        } catch (_) {}
      }
    } finally {
      await _trySetProperty(player, 'stream-record', '');
      await Future.delayed(const Duration(milliseconds: 800));
      try {
        await player.stop();
      } catch (_) {}
      try {
        player.dispose();
      } catch (_) {}
      await Future.delayed(const Duration(milliseconds: 800));
      _fullyStopped = true;
    }
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/mpv_stream_recorder.dart'), 'w', encoding='utf-8') as f: f.write(mpv_code)

    # 3. كتابة ملف background_recording_service بالكامل
    bg_service_code = """import 'dart:async';
import 'dart:io';
import 'package:shared_preferences/shared_preferences.dart';
import 'mpv_stream_recorder.dart';
import 'recordings_service.dart';
import 'auto_alerts_checker.dart';

const kLastRecordingFailureKey = 'last_recording_failure_v1';

class BackgroundRecordingService {
  BackgroundRecordingService._();
  static final BackgroundRecordingService instance = BackgroundRecordingService._();

  MpvStreamRecorder? _current;
  Timer? _ticker;
  Timer? _alertsTimer;
  bool _finishing = false;

  String? _channelId;
  String? _channelName;
  String? _outputPath;
  int? _startedAtMs;
  int? _maxDurationSeconds;

  final _progressController = StreamController<Map<String, dynamic>?>.broadcast();
  final _stoppedController = StreamController<Map<String, dynamic>?>.broadcast();

  Stream<Map<String, dynamic>?> get progressStream => _progressController.stream;
  Stream<Map<String, dynamic>?> get stoppedStream => _stoppedController.stream;

  bool get isRecording => _current != null;
  String? get recordingChannelId => _current == null ? null : _channelId;
  Duration get recordingElapsed => _current?.elapsed ?? Duration.zero;
  int? get recordingMaxDurationSeconds => _current == null ? null : _maxDurationSeconds;

  Future<void> ensureConfigured() async {}

  Future<void> ensureServiceRunning() async {
    _alertsTimer ??= Timer.periodic(const Duration(minutes: 5), (_) {
      runAutoAlertsCheck().catchError((_) {});
    });
    runAutoAlertsCheck().catchError((_) {});
  }

  Future<void> startRecording({
    required String channelId,
    required String channelName,
    required String playlistUrl,
    required String outputPath,
    int? maxDurationSeconds,
  }) async {
    if (_current != null) {
      await _finishRecording();
    }

    _channelId = channelId;
    _channelName = channelName;
    _outputPath = outputPath;
    _startedAtMs = DateTime.now().millisecondsSinceEpoch;
    _maxDurationSeconds = maxDurationSeconds;

    final recorder = MpvStreamRecorder(playlistUrl: playlistUrl, outputPath: outputPath);
    _current = recorder;

    recorder.run().catchError((_) {
      _finishRecording();
    });

    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      try {
        final elapsed = _current?.elapsed ?? Duration.zero;
        _progressController.add({
          'elapsedSeconds': elapsed.inSeconds,
          'channelId': _channelId,
        });
        if (_maxDurationSeconds != null && elapsed.inSeconds >= _maxDurationSeconds!) {
          _finishRecording();
        }
      } catch (_) {}
    });
  }

  Future<bool> stopRecording() => _finishRecording();

  Future<bool> _finishRecording() async {
    if (_finishing) return false;
    _finishing = true;
    bool success = false;
    try {
      _ticker?.cancel();
      _ticker = null;

      final rec = _current;
      final channelId = _channelId;
      final channelName = _channelName;
      final outputPath = _outputPath;
      if (rec == null) return false;
      
      rec.stop();
      
      for (int i = 0; i < 50 && !rec.isFullyStopped; i++) {
        await Future.delayed(const Duration(milliseconds: 200));
      }
      await Future.delayed(const Duration(milliseconds: 1000));

      final durationSeconds = _startedAtMs == null
          ? 0
          : ((DateTime.now().millisecondsSinceEpoch - _startedAtMs!) / 1000).round();

      if (channelName != null && outputPath != null) {
        try {
          final file = File(outputPath);
          final sizeBytes = await file.exists() ? await file.length() : 0;

          if (sizeBytes < 32 * 1024) {
            if (await file.exists()) {
              try { await file.delete(); } catch (_) {}
            }
            try {
              final prefs = await SharedPreferences.getInstance();
              await prefs.setString(
                kLastRecordingFailureKey,
                'لم نتمكن من تسجيل محتوى حقيقي من "$channelName" — '
                'رغم أن تشغيل القناة مباشرة يعمل بشكل طبيعي.',
              );
            } catch (_) {}
            success = false;
          } else {
            await RecordingsService.instance.add(RecordingItem(
              id: DateTime.now().millisecondsSinceEpoch.toString(),
              channelName: channelName,
              filePath: outputPath,
              createdAtMs: _startedAtMs ?? DateTime.now().millisecondsSinceEpoch,
              durationSeconds: durationSeconds,
            ));
            success = true;
          }
        } catch (_) {
          success = false;
        }
      }

      _stoppedController.add({
        'channelId': channelId,
        'channelName': channelName,
        'outputPath': outputPath,
        'durationSeconds': durationSeconds,
        'success': success,
      });
    } catch (_) {
    } finally {
      _current = null;
      _finishing = false;
    }
    return success;
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/background_recording_service.dart'), 'w', encoding='utf-8') as f: f.write(bg_service_code)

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
