// Bot vocabulary overlay (SOBRASV1, 15/12/2026).
//
// The product calls each delegated worker a "bot" (see `bots`) — never an
// "agent". The English catalog was migrated first; the non-English catalogs
// still carry the inherited technical noun in a handful of surfaces. This
// overlay rewrites only those keys, per locale, in the locale's own loanword:
// de/es/fr `Bot`, ru `бот`, ja `ボット`, zh/zh-hant `Bot`, ar `بوت`.
//
// It is applied AFTER the locale catalog is merged (see `catalog.ts`) and only
// carries keys that locale already overrides — a key a locale inherits from
// English keeps the English bot wording. `bot-vocabulary.test.ts` is the guard
// that keeps both layers honest.

import { mergeTranslations } from '@hermes/shared/i18n'

import type { TranslationOverrides } from './define-locale'
import { RU_PLURAL } from './ru_plural'
import type { BundledLocale, Locale, Translations } from './types'

/** Locale → its native word for "bot", used for the plural of `agentsCount`. */
export const BOT_VOCABULARY: Partial<Record<BundledLocale, TranslationOverrides>> = {
  de: {
    settings: {
      plugins: {
        installModal: {
          desktopOnlyNote: 'Nur-Desktop-Pakete installieren kein Backend-Bot-Plugin.',
          enableAgent: 'Bot-Plugin nach der Installation aktivieren'
        }
      },
      vault: {
        addDescription: 'Verschlüsselt auf diesem Rechner gespeichert. Der Bot sieht das Passwort nie.',
        sources: {
          lockedDesc:
            'Erkannt. Der Bot bittet Sie, ihn zu entsperren, wenn er einen Login braucht – oder entsperren Sie ihn jetzt.'
        }
      },
      gateway: {
        cloudDesc:
          'Melden Sie sich einmal bei bee.bot Cloud an und wählen Sie aus den Bots in Ihrem Konto – ohne eine URL einzufügen.',
        cloudNeedsSignIn: 'Melden Sie sich bei bee.bot Cloud an, um die Bots in Ihrem Konto zu finden.',
        cloudAgentsTitle: 'Ihre Bots',
        cloudLoadingAgents: 'Ihre Bots werden geladen…',
        cloudDiscoverFailed: 'Ihre bee.bot-Cloud-Bots konnten nicht geladen werden',
        cloudConnectFailed: 'Keine Verbindung zu diesem Bot möglich'
      },
      toolsets: {
        browserRealProfile: {
          prompt: {
            body:
              'Lassen Sie bee.bot mit einem Schnappschuss Ihres Standard-Browserprofils browsen, damit Websites bereits angemeldet öffnen, für den Bot und im In-App-Browser.'
          }
        }
      }
    },
    skills: {
      lockHint:
        'Der Bot kann diesen Skill nicht ändern, solange er gesperrt ist. Du kannst ihn weiterhin selbst bearbeiten.',
      unlockedHint:
        'Sperren, damit der Bot diesen Skill nicht ändert. Du kannst ihn weiterhin selbst bearbeiten.',
      plugins: {
        pageBlurb:
          'Ein Plugin kann diese App, den Bot oder beides erweitern – jede Hälfte hat einen eigenen Schalter.',
        empty: 'Für dieses Profil sind keine Bot-Plugins installiert.',
        loadFailed: 'Bot-Plugins konnten nicht geladen werden'
      }
    },
    agents: {
      close: 'Bots schließen',
      emptyDesc: 'Sobald eine Runde Arbeit delegiert, streamen die Unter-Bots ihren Fortschritt hierher.',
      agentsCount: count => `${count} ${count === 1 ? 'Bot' : 'Bots'}`
    },
    commandCenter: {
      maintenance: {
        curatorDesc: 'Hintergrundprüfung, die veraltete, von Bots erstellte Skills archiviert'
      }
    },
    messaging: { relayLink: { managedIntro: 'Die Konten dieses Bots werden im Nous Portal verknüpft.' } },
    webhooks: {
      fieldPromptPlaceholder: 'Anweisungen für den Bot, wenn dieser Webhook ausgelöst wird (optional)'
    },
    profiles: { displayNameTitle: 'Diesen Bot benennen' },
    composer: {
      switchingProfileSlow:
        'Verbindung wird noch hergestellt. Nachrichten, die du jetzt sendest, warten und gehen an diesen Bot.',
      commandDescs: {
        '/retry': 'Letzte Nachricht wiederholen (erneut an den Bot senden)',
        '/agents': 'Aktive Bots und laufende Aufgaben anzeigen',
        '/browser': 'Browser des Bots verwalten [connect|disconnect|status]'
      }
    },
    tips: { items: { messaging: { text: 'Verbinden Sie Telegram, Discord, Slack und mehr – derselbe Bot, dasselbe Gedächtnis.' } } }
  },
  es: {
    settings: {
      plugins: {
        installModal: {
          desktopOnlyNote: 'Los paquetes solo de escritorio no instalan un plugin del bot en el backend.',
          enableAgent: 'Activar el plugin del bot tras instalarlo'
        }
      },
      vault: {
        addDescription: 'Se guarda cifrado en este equipo. El bot nunca ve la contraseña.',
        sources: {
          lockedDesc:
            'Detectado. El bot te pedirá desbloquearlo cuando necesite un inicio de sesión, o puedes desbloquearlo ahora.'
        }
      },
      gateway: {
        cloudDesc:
          'Inicia sesión una vez en bee.bot Cloud y elige uno de los bots de tu cuenta; no tienes que pegar ninguna URL.',
        cloudNeedsSignIn: 'Inicia sesión en bee.bot Cloud para descubrir los bots de tu cuenta.',
        cloudAgentsTitle: 'Tus bots',
        cloudLoadingAgents: 'Cargando tus bots…',
        cloudDiscoverFailed: 'No se pudieron cargar tus bots de bee.bot Cloud',
        cloudConnectFailed: 'No se pudo conectar con ese bot'
      },
      toolsets: {
        browserRealProfile: {
          prompt: {
            body:
              'Deja que bee.bot navegue con una instantánea de tu perfil predeterminado del navegador, para que los sitios se abran con la sesión ya iniciada, para el bot y en el navegador integrado.'
          }
        }
      }
    },
    skills: {
      lockHint:
        'El bot no puede cambiar este skill mientras esté bloqueado. Tú puedes seguir editándolo.',
      unlockedHint:
        'Bloquéalo para que el bot no pueda cambiar este skill. Tú puedes seguir editándolo.',
      plugins: {
        pageBlurb:
          'Un plugin puede ampliar esta app, el bot o ambos; cada mitad tiene su propio interruptor.',
        empty: 'No hay plugins del bot instalados para este perfil.',
        loadFailed: 'No se pudieron cargar los plugins del bot'
      }
    },
    agents: {
      close: 'Cerrar bots',
      emptyDesc: 'Cuando un turno delegue trabajo, los bots hijos mostrarán su progreso aquí.',
      agentsCount: count => `${count} ${count === 1 ? 'bot' : 'bots'}`
    },
    commandCenter: {
      maintenance: {
        curatorDesc: 'Revisión en segundo plano que archiva skills creados por bots que ya no se usan'
      }
    },
    messaging: { relayLink: { managedIntro: 'Las cuentas de este bot se vinculan desde Nous Portal.' } },
    webhooks: {
      fieldPromptPlaceholder: 'Instrucciones para el bot cuando se active este webhook (opcional)'
    },
    profiles: { displayNameTitle: 'Ponle nombre a este bot' },
    composer: {
      switchingProfileSlow:
        'Aún conectando. Los mensajes que envíes ahora esperarán y llegarán a este bot.',
      commandDescs: {
        '/retry': 'Reintentar el último mensaje (reenviarlo al bot)',
        '/agents': 'Mostrar los bots activos y las tareas en curso',
        '/browser': 'Gestionar el navegador del bot [connect|disconnect|status]'
      }
    },
    tips: { items: { messaging: { text: 'Conecta Telegram, Discord, Slack y más: el mismo bot, la misma memoria.' } } }
  },
  fr: {
    settings: {
      plugins: {
        installModal: {
          desktopOnlyNote: "Les paquets réservés au Desktop n'installent aucun plugin bot dans le backend.",
          enableAgent: "Activer le plugin du bot après l'installation"
        }
      },
      vault: {
        addDescription: 'Enregistré chiffré sur cet ordinateur. Le bot ne voit jamais le mot de passe.',
        sources: {
          lockedDesc:
            "Détecté. Le bot vous demandera de le déverrouiller lorsqu'il en a besoin, ou déverrouillez maintenant."
        }
      },
      gateway: {
        cloudDesc:
          "Connectez-vous une fois à bee.bot Cloud et choisissez parmi les bots de votre compte — pas d'URL à coller.",
        cloudNeedsSignIn: 'Connectez-vous à bee.bot Cloud pour découvrir les bots de votre compte.',
        cloudAgentsTitle: 'Vos bots',
        cloudLoadingAgents: 'Chargement de vos bots…',
        cloudDiscoverFailed: 'Impossible de charger vos bots bee.bot Cloud',
        cloudConnectFailed: 'Impossible de se connecter à ce bot'
      },
      toolsets: {
        browserRealProfile: {
          prompt: {
            body:
              "Autorisez bee.bot à naviguer avec un instantané de votre profil de navigateur par défaut afin que les sites s'ouvrent avec vos sessions déjà connectées, pour le bot et dans le navigateur intégré."
          }
        }
      }
    },
    skills: {
      lockHint:
        'Le bot ne peut pas modifier ce skill tant qu’il est verrouillé. Vous pouvez toujours le modifier vous-même.',
      unlockedHint:
        'Verrouillez-le pour que le bot ne puisse pas modifier ce skill. Vous pouvez toujours le modifier vous-même.',
      plugins: {
        pageBlurb:
          'Un plugin peut étendre cette application, le bot ou les deux — chaque moitié a son propre interrupteur.',
        empty: 'Aucun plugin de bot installé pour ce profil.',
        loadFailed: 'Impossible de charger les plugins du bot'
      }
    },
    agents: {
      close: 'Fermer les bots',
      emptyDesc: 'Quand un tour délègue du travail, les bots enfants diffusent leur progression ici.',
      agentsCount: count => `${count} ${count === 1 ? 'bot' : 'bots'}`
    },
    commandCenter: {
      maintenance: {
        curatorDesc: 'Revue en arrière-plan qui archive les skills bot obsolètes'
      }
    },
    messaging: { relayLink: { managedIntro: 'Les comptes de ce bot se lient depuis Nous Portal.' } },
    webhooks: {
      fieldPromptPlaceholder: 'Instructions pour le bot quand ce webhook se déclenche (facultatif)'
    },
    profiles: { displayNameTitle: 'Nommer ce bot' },
    composer: {
      switchingProfileSlow:
        'Connexion en cours. Les messages envoyés maintenant attendront et iront à ce bot.',
      commandDescs: {
        '/retry': 'Réessayer le dernier message (le renvoyer au bot)',
        '/agents': 'Afficher les bots actifs et les tâches en cours',
        '/browser': 'Gérer le navigateur du bot [connect|disconnect|status]'
      }
    },
    tips: { items: { messaging: { text: 'Connectez Telegram, Discord, Slack et plus encore : même bot, même mémoire.' } } }
  },
  ja: {
    settings: {
      vault: {
        addDescription: 'このマシン上に暗号化して保存されます。ボットがパスワードを見ることはありません。',
        sources: {
          lockedDesc:
            '検出済み。ボットがログイン情報を必要とするときにロック解除を求めます。今すぐ解除することもできます。'
        }
      },
      toolsets: {
        browserRealProfile: {
          prompt: {
            body:
              'bee.bot が既定ブラウザプロファイルのスナップショットでブラウジングできるようにすると、ボットでもアプリ内ブラウザでも、サイトはログイン済みの状態で開きます。'
          }
        }
      }
    },
    skills: {
      lockHint: 'ロック中はボットがこのスキルを変更できません。自分では引き続き編集できます。',
      unlockedHint:
        'ロックすると、ボットはこのスキルを変更できなくなります。自分では引き続き編集できます。',
      plugins: {
        pageBlurb: 'プラグインはこのアプリ、ボット、または両方を拡張できます。それぞれに独立したスイッチがあります。'
      }
    },
    agents: {
      close: 'ボットを閉じる',
      emptyDesc: 'ターンで作業を委任すると、子ボットの進捗状況がここにストリームされます。',
      agentsCount: count => `${count} ボット`
    },
    messaging: { relayLink: { managedIntro: 'このボットのアカウントは Nous Portal からリンクします。' } },
    composer: {
      switchingProfileSlow:
        'まだ接続中です。今送信したメッセージは接続を待ってからこのボットに届きます。',
      commandDescs: {
        '/retry': '最後のユーザーメッセージをボットに再送信',
        '/agents': 'アクティブなボットとタスクを表示',
        '/browser': 'ボットのブラウザーを管理 [connect|disconnect|status]'
      }
    },
    tips: {
      items: { messaging: { text: 'Telegram、Discord、Slack などに接続。同じボット、同じ記憶のままです。' } }
    }
  },
  zh: {
    settings: {
      plugins: {
        installModal: {
          desktopOnlyNote: '仅桌面包不会安装后端 Bot 插件。',
          enableAgent: '安装后启用 Bot 插件'
        }
      },
      vault: {
        addDescription: '加密保存在本机。Bot 永远不会看到密码。',
        sources: {
          lockedDesc: '已检测到。Bot 需要登录信息时会请你解锁，也可立即解锁。'
        }
      },
      gateway: {
        cloudDesc: '只需登录 bee.bot Cloud 一次，即可从你账户下的 Bot 中选择——无需粘贴 URL。',
        cloudNeedsSignIn: '登录 bee.bot Cloud 以发现你账户下的 Bot。',
        cloudAgentsTitle: '你的 Bot',
        cloudLoadingAgents: '正在加载你的 Bot…',
        cloudDiscoverFailed: '无法加载你的 bee.bot Cloud Bot',
        cloudConnectFailed: '无法连接到该 Bot'
      },
      toolsets: {
        browserRealProfile: {
          prompt: {
            body:
              '让 bee.bot 使用默认浏览器配置文件的快照进行浏览，无论是 Bot 还是应用内浏览器，网站打开时即已登录。'
          }
        }
      }
    },
    skills: {
      lockHint: '锁定期间，Bot 无法更改此技能。你仍可以自己编辑。',
      unlockedHint: '锁定后，Bot 将无法更改此技能。你仍可以自己编辑。',
      plugins: {
        pageBlurb: '插件可以扩展本应用、Bot，或两者 — 每一半都有自己的开关。',
        empty: '此配置尚未安装任何 Bot 插件。',
        loadFailed: '无法加载 Bot 插件'
      }
    },
    agents: {
      close: '关闭 Bot',
      emptyDesc: '当某个回合派发任务时，子 Bot 会在此实时显示进度。',
      agentsCount: count => `${count} 个 Bot`
    },
    commandCenter: {
      maintenance: { curatorDesc: '后台审查并归档过期的 Bot 自建技能' }
    },
    messaging: { relayLink: { managedIntro: '此 Bot 的账号在 Nous Portal 中关联。' } },
    webhooks: { fieldPromptPlaceholder: '此 Webhook 触发时给 Bot 的说明（可选）' },
    profiles: { displayNameTitle: '为 Bot 命名' },
    composer: {
      switchingProfileSlow: '仍在连接。现在发送的消息会等待连接完成后发给此 Bot。',
      commandDescs: {
        '/retry': '重试最后一条消息（重新发送给 Bot）',
        '/agents': '显示活跃的 Bot 与正在运行的任务',
        '/browser': '管理 Bot 浏览器 [connect|disconnect|status]'
      }
    },
    tips: { items: { messaging: { text: '接入 Telegram、Discord、Slack 等 — 同一个 Bot，同一份记忆。' } } }
  },
  'zh-hant': {
    settings: {
      vault: {
        addDescription: '加密儲存在此裝置上。Bot 永遠不會看到密碼。',
        sources: { lockedDesc: '已偵測到。Bot 需要登入資訊時會請你解鎖，也可立即解鎖。' }
      },
      toolsets: {
        browserRealProfile: {
          prompt: {
            body:
              '讓 bee.bot 使用預設瀏覽器設定檔的快照進行瀏覽，無論是 Bot 還是應用程式內瀏覽器，網站開啟時即已登入。'
          }
        }
      }
    },
    skills: {
      lockHint: '鎖定期間，Bot 無法變更此技能。你仍可自行編輯。',
      unlockedHint: '鎖定後，Bot 將無法變更此技能。你仍可自行編輯。',
      plugins: {
        pageBlurb: '外掛可以擴充本應用程式、Bot，或兩者 — 每一部分都有自己的開關。'
      }
    },
    agents: {
      close: '關閉 Bot',
      emptyDesc: '當某個回合派發任務時，子 Bot 會在此即時顯示進度。',
      agentsCount: count => `${count} 個 Bot`
    },
    messaging: { relayLink: { managedIntro: '此 Bot 的帳號在 Nous Portal 中連結。' } },
    composer: {
      switchingProfileSlow: '仍在連線。現在傳送的訊息會等待連線完成後送給此 Bot。',
      commandDescs: {
        '/retry': '重試最後一則訊息（重新傳送給 Bot）',
        '/agents': '顯示作用中的 Bot 與執行中的任務',
        '/browser': '管理 Bot 瀏覽器 [connect|disconnect|status]'
      }
    },
    tips: {
      items: { messaging: { text: '接上 Telegram、Discord、Slack 等 — 同一個 Bot，同一份記憶。' } }
    }
  },
  ru: {
    settings: {
      plugins: {
        installModal: {
          desktopOnlyNote: 'Пакеты только для приложения не устанавливают плагин бота.',
          enableAgent: 'Включить плагин бота после установки'
        }
      },
      gateway: {
        cloudDesc:
          'Войдите в bee.bot Cloud один раз и выбирайте ботов из своего аккаунта — без вставки URL.',
        cloudNeedsSignIn: 'Войдите в bee.bot Cloud, чтобы обнаружить ботов в вашем аккаунте.',
        cloudAgentsTitle: 'Ваши боты',
        cloudLoadingAgents: 'Загрузка ваших ботов…',
        cloudDiscoverFailed: 'Не удалось загрузить ботов bee.bot Cloud',
        cloudConnectFailed: 'Не удалось подключиться к этому боту'
      }
    },
    skills: {
      lockHint: 'Пока навык заблокирован, бот не может его менять. Вы по-прежнему можете редактировать его сами.',
      unlockedHint:
        'Заблокируйте навык, чтобы бот не мог его менять. Вы по-прежнему можете редактировать его сами.',
      plugins: {
        pageBlurb: 'Плагин может расширять приложение, бота или оба сразу — у каждой части свой переключатель.'
      }
    },
    agents: {
      close: 'Закрыть ботов',
      emptyDesc: 'Когда ход делегирует работу, дочерние боты стримят свой прогресс сюда.',
      agentsCount: count => `${count} ${RU_PLURAL(count, 'бот', 'бота', 'ботов')}`
    },
    commandCenter: {
      maintenance: {
        curatorDesc: 'Фоновый обзор, архивирующий устаревшие навыки, созданные ботом'
      }
    },
    messaging: { relayLink: { managedIntro: 'Аккаунты этого бота привязываются в Nous Portal.' } },
    webhooks: {
      fieldPromptPlaceholder: 'Инструкции для бота при срабатывании этого вебхука (необязательно)'
    },
    profiles: { displayNameTitle: 'Название этого бота' },
    composer: {
      switchingProfileSlow:
        'Подключение ещё идёт. Сообщения, отправленные сейчас, дождутся его и уйдут этому боту.',
      commandDescs: {
        '/retry': 'Повторно отправить последнее сообщение боту',
        '/agents': 'Показать активных ботов и выполняемые задачи',
        '/browser': 'Управлять браузером бота [connect|disconnect|status]'
      }
    }
  },
  ar: {
    settings: {
      vault: {
        addDescription: 'تُخزَّن مشفّرة على هذا الجهاز. لا يرى البوت كلمة المرور أبداً.',
        sources: { lockedDesc: 'مكتشف. سيطلب منك البوت فتحه عند الحاجة إلى بيانات دخول، أو افتحه الآن.' }
      }
    },
    skills: {
      lockHint: 'لا يمكن للبوت تغيير هذه المهارة ما دامت مقفلة. لا يزال بإمكانك تعديلها بنفسك.',
      unlockedHint: 'اقفلها لمنع البوت من تغيير هذه المهارة. لا يزال بإمكانك تعديلها بنفسك.',
      plugins: {
        pageBlurb: 'يمكن للإضافة توسيع هذا التطبيق أو البوت أو كليهما — ولكل جزء مفتاح تشغيل مستقل.'
      }
    },
    agents: {
      close: 'إغلاق البوتات',
      emptyDesc: 'عندما يفوّض دور ما عملا، تبثّ البوتات الأبناء تقدّمها هنا.',
      agentsCount: count => `${count} ${count === 1 ? 'بوت' : 'بوتات'}`
    },
    messaging: { relayLink: { managedIntro: 'تُربط حسابات هذا البوت من Nous Portal.' } },
    composer: {
      switchingProfileSlow:
        'لا يزال الاتصال جاريًا. الرسائل التي ترسلها الآن ستنتظر ثم تُرسل إلى هذا البوت.',
      commandDescs: {
        '/retry': 'إعادة إرسال آخر رسالة إلى البوت',
        '/agents': 'عرض البوتات النشطة والمهام الجارية',
        '/browser': 'إدارة متصفح البوت [connect|disconnect|status]'
      }
    },
    tips: {
      items: { messaging: { text: 'اربطه بـ Telegram وDiscord وSlack وغيرها — البوت نفسه والذاكرة نفسها.' } }
    }
  }
}

/** Localized agent nouns that must never appear in a bot-facing string. The
 *  English entry is a whole word; the others are inflection stems. */
const AGENT_NOUN_SOURCES: Record<Locale, string> = {
  en: '\\bagents?\\b',
  de: 'Agent|Akteur',
  es: 'agente',
  fr: 'agent',
  ja: 'エージェント',
  zh: '智能体|代理',
  'zh-hant': '智能体|代理',
  ru: 'агент',
  ar: 'وكيل|وكلاء'
}

/** Every agent-noun match in `value` for `locale` (empty when clean). Shared by
 *  the guard test and by anyone auditing a new string. */
export function collectAgentNouns(locale: Locale, value: string): string[] {
  const source = AGENT_NOUN_SOURCES[locale]

  return source ? [...value.matchAll(new RegExp(source, 'gi'))].map(match => match[0]) : []
}

/** Layer the locale's bot vocabulary over an already-merged catalog. */
export function applyBotVocabulary(locale: BundledLocale, catalog: Translations): Translations {
  const override = BOT_VOCABULARY[locale]

  return override ? mergeTranslations<Translations>(catalog, override) : catalog
}
