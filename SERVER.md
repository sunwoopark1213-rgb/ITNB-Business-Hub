# VM 006 운영 준비 · v1.0 RC1

직원은 각자 VDI에서 사내 HTTPS 주소만 엽니다. 전용 영구 VM 한 대에 Python 3.12, PostgreSQL 17과 동일 버전 클라이언트, TLS 프록시를 설치합니다. 초기 기준은 4 vCPU, RAM 8 GB, SSD 120 GB입니다. 이 구성은 단일 장애점을 갖습니다. 이중화와 재해 복구는 별도 인프라 작업입니다.

## 1. 배포 전 준비

- VM 스냅샷과 기존 DB 사본을 별도로 보관합니다. 기존 앱을 중지하고 Windows의 경우 사용자 홈 아래 `.itnb-hub/hub.db`와 관련 파일을 안전하게 복사합니다. 테스트는 가상 자료로 먼저 진행합니다.
- Ubuntu에서 로그인 불가 서비스 계정 `itnb`를 만들고 /opt/itnb에 코드를 배치합니다. 코드 디렉터리는 읽기 전용, /var/lib/itnb는 itnb 소유로 권한 700을 권장합니다. venv에 requirements.txt를 설치합니다. pg_dump와 pg_restore가 서비스 PATH에서 실행되어야 합니다.
- PostgreSQL의 로컬 소켓과 peer 인증을 사용하면 비밀번호를 파일에 저장할 필요가 없습니다. 신규 설치 시 DB 관리자 계정으로 아래 명령을 실행합니다. DB 외부 공개는 필요 없습니다. pg_dump는 데이터베이스 전체를 읽으므로 업무 전용 DB를 만들고 앱 계정으로 해당 DB와 테이블을 소유하세요. 타 계정의 테이블이 섞인 공유 DB에서는 백업이 실패할 수 있습니다.

```sh
createuser --no-superuser --no-createdb --no-createrole itnb
createdb -O itnb -E UTF8 itnb_hub
```

## 2. 기존 자료 이전 또는 신규 관리자 등록

서비스 계정으로 /opt/itnb에서 실행합니다. 아래 설정은 현재 셸에만 적용됩니다.

```sh
export HUB_HOME=/var/lib/itnb
export HUB_DATABASE_URL='dbname=itnb_hub user=itnb host=/var/run/postgresql'
export HUB_DEMO=0
unset HUB_HTTPS_HOST
```

**기존 v0.10 사용 시** 비어 있는 새 DB로 한 번만 이전합니다. 원본은 읽기 전용이며 테이블 구조와 건수를 검사합니다. 사용자, 권한, 이력, 전표와 수금까지 복사합니다. 가상 demo.db는 사용하지 마세요.

```sh
.venv/bin/python storage.py /var/lib/itnb/hub.db
```

**신규 설치 시** 이전 단계는 건너뜁니다. 두 경우 모두 `.venv/bin/python app.py` 실행 후 VM 로컬 또는 SSH 터널로 http://127.0.0.1:8765 에 접속합니다. 첫 계정을 만들거나 기존 관리자 계정으로 로그인합니다. 거래처 건수, 원장 합계, 미수금, 계정 권한을 대조하고 앱을 종료합니다. 양식과 첨부 문서는 별도로 복사합니다. 이상이 있으면 쓰기를 중지하고 보관한 기존 앱과 원본 DB로 복귀합니다. 전환 이후 작성한 데이터는 자동 역이전되지 않습니다.

## 3. 서비스 시작과 접속

루트 소유 권한 600의 /etc/itnb.env 예시입니다. 도메인은 내부 DNS와 인증서에 맞게 변경합니다.

```ini
HUB_HOME=/var/lib/itnb
HUB_DEMO=0
HUB_DATABASE_URL="dbname=itnb_hub user=itnb host=/var/run/postgresql"
HUB_HTTPS_HOST=hub.example.internal
# HUB_BACKUP_DIR=/mnt/itnb-backup/hub
```

동일 VM의 Nginx 등에서 HTTPS 443만 사내망에 열고 원래 Host와 Origin을 보존해 http://127.0.0.1:8765 로 전달합니다. 요청 크기는 13 MiB 이상을 허용하고 HTTP 직접 접속은 차단합니다. 관리자 로그인과 HTTPS 동작을 확인합니다.

```sh
sudo install -m 644 itnb.service /etc/systemd/system/itnb.service
sudo systemctl daemon-reload
sudo systemctl enable --now itnb
sudo systemctl status itnb
sudo journalctl -u itnb -n 50
```

재부팅 후 상태를 한 번 더 확인합니다. 세션은 재시작 시 만료됩니다. 외부 모니터링에서 내부 HTTPS의 /healthz를 확인하고 503 또는 연결 실패 시 운영자에게 알림을 보내도록 연결하세요. 앱 자체는 운영 관리와 관리자 화면에 자동 백업 실패를 표시합니다. 서버 중단 시 별도 모니터가 필요합니다.

## 4. 백업과 복원

자동 백업은 하루 한 번, 로컬 일별 14개를 보관합니다. 수동 백업과 외부 사본은 별도로 용량과 보존 정책을 설정하세요. PostgreSQL은 HUB_HOME/server-backups 안에 .dump로 보관합니다. HUB_BACKUP_DIR은 이미 마운트된 전용 폴더를 지정합니다. 마운트가 풀리면 하위 폴더가 존재하지 않도록 구성하세요. NAS는 선택 사항입니다. 백업 폴더와 문서 검색 폴더를 분리하세요. 백업은 암호화된 볼륨과 접근제어로 보호하세요.

복원 시 앱을 중지하고 현재 DB도 보관합니다. 새 빈 DB itnb_recovered를 itnb 소유로 생성하고 서비스 계정으로 아래를 실행합니다.

```sh
pg_restore --exit-on-error --no-owner -d itnb_recovered /경로/백업.dump
psql -d itnb_recovered -c 'SELECT count(*), sum(amount) FROM receipts WHERE id NOT IN (SELECT receipt FROM reversed_receipts)'
```

원본 합계와 대조한 뒤 서비스 환경 파일에서 DB 이름을 교체하고 재시작합니다. restore.bat은 SQLite 전용입니다. 가상 DB에서 먼저 복구 훈련을 진행하세요.

## 5. 운영 전 확인 항목

- 첫 납품부터 견적 품목을 잠급니다. 변경 견적은 프로젝트 복제를 이용하세요. 취소는 수금과 연결 매출을 먼저 정정한 뒤 수행합니다.
- 신규 납품의 부가세는 누적 공급가액의 10%를 원 단위 반올림한 뒤 이전 누적 세액을 뺍니다. 기존 회차별 계산으로 시작한 사업의 납품액은 유지합니다. 취소는 최신 회차부터 진행합니다. 청구액은 VAT 포함이며 입금은 해당 납품의 청구 순서대로 배분합니다. 여러 회차를 묶은 청구나 납품 전 선수금은 별도 처리하세요.
- 매출은 공급가액 기준입니다. 분할 매출은 원장에 직접 기록합니다. 납품 완료 후 전체 견적을 매출로 등록할 때 기존 부분 매출이 있으면 중복 반영을 막습니다. 기존 자료의 차이는 자동 수정하지 않습니다.
- DB 쓰기는 거래 일관성을 위해 직렬화합니다. 잠금 획득만 재시도하며 입금 요청을 자동 재전송하지 않습니다. 저장 실패 시 등록 여부를 확인한 뒤 다시 시도하세요.
- VM에서 실제 사용자 역할별 로그인, 동시 업무, 프록시, 재부팅, NAS 끊김, 서비스 계정 파일 권한을 확인합니다. 실제 승인 전까지 원본 자료는 별도로 유지하세요.

## RC1 재검증 기록

| 검증 조건 | 결과 |
| --- | --- |
| 기존 문서·포털·배포·실습 및 신규 서버 테스트 5종 | 모두 통과 |
| PostgreSQL 17.12 및 SQLite, 납품 후 판매가 100만 원 → 150만 원 변경과 삭제 시도 | 확정된 원래 단가와 버전 유지 |
| 2대 중 1대씩 납품, 첫 납품 40만 원과 70만 원으로 분할 청구 | 중복·초과 청구 차단, 2회차 파일 70만 원 확인 |
| 110만 원 청구에 10만 원씩 동시 요청 20건 | 서로 다른 입금번호 11건만 반영 |
| 장시간 쓰기 잠금 | 저장 요청 503, 기존 납품 유지 |
| SQLite 이전본과 pg_restore 복원본 | 입금 11건 110만 원과 청구 합계 220만 원 일치 |
| v0.10 가상 데이터 이전 | 잔액 20만 원과 청구서 다운로드 확인 |
| Waitress, PostgreSQL, 거래처 5천 건 추가, 20개 계정으로 홈 GET 100건 | HTTP 100건 성공, p95 87ms, 최대 91ms |

격리된 Linux 환경의 가상 데이터로 검사했습니다. 마지막 행은 동일 머신의 HTTP 왕복 단일 측정입니다. Citrix 구간, TLS, 브라우저 렌더링, 실제 업무량과 장시간 쓰기 부하는 포함하지 않습니다. VM 장애 전환과 실제 NAS 복구는 현장 검증이 필요합니다.
